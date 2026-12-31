"""A run: read the Sheet, claim each waiting company, and take it to a verdict.

Nothing that goes wrong with one company stops the others.
"""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime

from app import confidence, db, evidence, find_website, judge, rubric
from app import sheet as sh
from app.browser import open_browser
from app.config import Settings, redact
from app.llm import LLM, LLMUnavailable
from app.progress import LiveProgress, Progress
from app.sheet import Sheet, SheetError, Work
from app.signals import SignalResult, github, isolated, jobs, news, website

MAX_FAILURES = 3


class _Removed(Exception):
    """The row was deleted, or now names another company."""


def run(conn, settings: Settings, open_sheet: Callable[[], Sheet], trigger: str, log=print) -> dict:
    db.expire_runs(conn)
    run_id = db.start_run(conn, trigger)
    counts = {"done": 0, "pending": 0, "failed": 0, "skipped": 0, "needs_website": 0,
              "removed": 0}

    def report(message: str) -> None:
        log(message)
        db.heartbeat(conn, run_id)  # shows that this worker is still alive

    tried: set[str] = set()
    try:
        sheet = open_sheet()  # inside the try, so a Sheet that cannot be opened ends the run
        llm = LLM(settings, report)
        # The Sheet is read again after every company, so rows added meanwhile join this run.
        for _ in range(settings.max_per_run):
            read_at = db.now(conn)
            waiting = queue_waiting(conn, sheet, run_id, tried)
            report(f"run {run_id}: {len(waiting)} companies waiting")
            if not waiting:
                break
            tried.add(waiting[0].key)
            item = waiting[0]
            if not item.domain:
                item = _find_domain(conn, sheet, run_id, item, report)
                if isinstance(item, str):
                    counts[item] += 1
                    db.save_counts(conn, run_id, counts)
                    continue
                tried.add(item.key)
            company_id = db.upsert_company(conn, item.domain, item.name, item.website_source)
            company = db.claim(conn, company_id, run_id, read_at, settings.claim_minutes)
            if not company:
                report(f"run {run_id}: {item.domain} skipped, another run has it")
                counts["skipped"] += 1
                continue
            counts[_one(conn, settings, llm, sheet, run_id, company, item, report)] += 1
            db.save_counts(conn, run_id, counts)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, SheetError) else f"{type(exc).__name__}: {exc}"
        db.finish_run(conn, run_id, "failed", redact(reason), counts)
        raise
    db.finish_run(conn, run_id, "completed", summary=counts)
    log(f"run {run_id}: finished {counts}")
    return {"run_id": run_id, **counts}


def queue_waiting(conn, sheet: Sheet, run_id: int, tried: set[str]) -> list[Work]:
    """Mark every waiting row as queued, in the Sheet and in the database."""
    busy = db.busy_domains(conn)
    waiting, stuck = sheet.find_work(db.saved_results(conn, MAX_FAILURES), busy, tried)
    db.save_queue(conn, run_id, waiting, stuck, tried | busy)
    return waiting


def _find_domain(conn, sheet: Sheet, run_id: int, item: Work, log) -> Work | str:
    """For a row with only a name: fill in its website, or say how the row ended."""
    progress = LiveProgress(conn, run_id, item.key)
    try:
        progress.start()
        progress.step("finding_website")
        progress.say("lookup", f"Looking for the website of {item.name}", "now")
        sheet.update_nameless(item.name, {"Status": sh.PROCESSING, "Notes": ""})
        domain, note = find_website.find(item.name)
        log(f"      {item.name}: {domain or 'no website'} ({note})")
        answer = {"Website": domain} if domain else {
            "Status": sh.NEEDS_WEBSITE, "Notes": note}
        if not sheet.update_nameless(item.name, answer):
            # Deleted, or someone typed the website meanwhile. Theirs counts, not our guess.
            db.leave_queue(conn, item.key)
            return "removed"
        if not domain:
            db.stop_waiting(conn, item.key, "needs_website", note)
            return "needs_website"
    except Exception as exc:
        log(f"      {item.name}: lookup failed: {redact(exc, 160)}")
        note = "Looking up the website failed. The next run tries again"
        db.stop_waiting(conn, item.key, "pending", note)
        try:
            sheet.update_nameless(item.name, {"Status": sh.PENDING, "Notes": note})
        except Exception as again:
            log(f"      could not update the Sheet: {redact(again, 120)}")
        return "failed"
    found = Work(item.name, domain, domain, note)
    progress.say("lookup", f"Found the website: {domain}")
    db.set_queue_key(conn, item.key, found.key)
    return found


def _one(conn, settings, llm, sheet: Sheet, run_id, company, item: Work, log) -> str:
    """Process one claimed company. Always releases the claim and never raises."""
    log(f"run {run_id}: {item.domain} claimed")
    verdict = None

    class Watched(LiveProgress):
        def step(self, name: str) -> None:
            if name == "judging" and _is_gone(sheet, item.domain):
                raise _Removed  # before spending a model call on it
            super().step(name)

    progress = Watched(conn, run_id, item.key)
    try:
        if not item.website_source:  # otherwise the website lookup already started the feed
            progress.start()
        if company["resume_from"] == "sync":
            verdict = db.latest_verdict(conn, company["id"])
            log("      verdict was already saved, only the Sheet write is left")
        else:
            progress.step("reading_website")
            if not sheet.update(item.domain, {"Status": sh.PROCESSING, "Notes": ""}):
                raise _Removed
        if not verdict:
            reuse = company["resume_from"] == "judge"
            verdict = assess(conn, settings, llm, run_id, company["id"], item, reuse, log,
                             company["website_source"], progress)
        progress.step("saving")
        progress.say("save", "Writing the verdict to the Google Sheet", "now")
        if not sheet.update(item.domain, _verdict_cells(verdict, company["website_source"])):
            raise _Removed
    except _Removed:
        log("      no longer in the Sheet, stopped")
        db.release(conn, company["id"], run_id, resume_from=None, failed=False)
        db.leave_queue(conn, item.key)
        return "removed"
    except LLMUnavailable as exc:
        log(f"      no LLM available, left {sh.PENDING}: {exc}")
        note = ("The free AI models have reached their limit for now. What was collected is saved, "
                "and the next run continues from there")
        _stop(conn, sheet, item, sh.PENDING, note)
        db.release(conn, company["id"], run_id, resume_from="judge", failed=False)
        return "pending"
    except Exception as exc:
        problem = redact(f"{type(exc).__name__}: {exc}", 160)
        log(f"      failed: {problem}")
        if verdict:
            _stop(conn, sheet, item, sh.PENDING, "The verdict is ready, but writing it to the "
                  "Sheet failed. The next run writes it again")
        elif company["failures"] % MAX_FAILURES + 1 == MAX_FAILURES:  # a retry gets 3 new tries
            _stop(conn, sheet, item, sh.FAILED, f"Stopped after {MAX_FAILURES} failed tries "
                  f"({problem}). To try again, clear the Status in the Sheet")
        else:
            _stop(conn, sheet, item, sh.PENDING, "Something went wrong, and the next run tries "
                  f"again ({problem})")
        db.release(
            conn, company["id"], run_id, resume_from="sync" if verdict else None, failed=True
        )
        return "failed"
    progress.say("save", "Verdict written to the Google Sheet")
    db.release(conn, company["id"], run_id, resume_from=None, failed=False)
    db.leave_queue(conn, item.key)
    log(f"      {verdict['verdict']} / {verdict['route']} / {verdict['score']} saved and synced")
    return "done"


def _is_gone(sheet: Sheet, domain: str) -> bool:
    try:
        return not sheet.contains(domain)
    except Exception:  # not knowing is no reason to throw the work away
        return False


def _stop(conn, sheet: Sheet, item: Work, status: str, note: str) -> None:
    """Show why a company is not finished, on the dashboard and in the Sheet."""
    db.stop_waiting(conn, item.key, status.lower(), note)
    _try_update(sheet, item.domain, status, note)


def _try_update(sheet: Sheet, domain: str, status: str, note: str) -> None:
    try:
        sheet.update(domain, {"Status": status, "Notes": note})
    except Exception as exc:  # the database still knows what is left to do
        print("      could not update the Sheet:", redact(exc, 120))


def _verdict_cells(v: dict, website_source: str | None) -> dict[str, str]:
    found = website_source and (
        f"Website found automatically: {website_source}. If it is the wrong company, correct the "
        "website and clear Status."
    )
    side = v["details"]["sides"].get(v["details"].get("best_side"), {"criteria": {}})
    quotes = []
    ranked = sorted(side["criteria"].values(), key=lambda c: -c["score"] * c["weight"])
    for criterion in ranked:
        for cite in criterion["citations"][:1]:
            line = f"\"{cite['quote']}\" - {cite['url']}"
            if line not in quotes:
                quotes.append(line)
    return {
        "Status": sh.DONE,
        "Verdict": v["verdict"],
        "Route": v["route"],
        "Score": str(v["score"]),
        "Confidence": f"{v['confidence']} ({confidence.label(float(v['confidence']))})",
        "Reasoning": v["reasoning"],
        "Evidence": "\n".join(quotes[:4]),
        "Follow-up question": v["follow_up_question"],
        "Notes": "\n".join(filter(None, [v["cap_reason"], found, v["details"].get("gaps")])),
        "Last updated": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
    }


def assess(conn, settings, llm, run_id, company_id, item: Work, reuse_signals: bool, log,
           website_source: str | None = None, progress: Progress | None = None) -> dict:
    """Signals -> evidence -> judge -> checked verdict, saving each step."""
    progress = progress or Progress()
    results = db.recent_signals(conn, company_id) if reuse_signals else []
    if results:
        progress.say("reuse", "Using the research saved by the last run")
        log("      reusing the signals saved by the last run")
    else:
        results = collect_signals(settings, item.name, item.domain, progress)
        for result in results:
            db.save_signal(conn, company_id, run_id, result)
        db.drop_other_signals(conn, company_id, [r.kind for r in results])
    for r in results:
        log(f"      {r.kind:<8}{r.status:<8}{len(r.snippets):>4} snippets "
            f"{r.duration_ms / 1000:>5.1f}s  {r.error or ''}")

    gaps = [f"{r.kind} ({r.error})" for r in results if r.status in ("blocked", "error")]
    gaps_note = f"Could not read: {'; '.join(gaps)}" if gaps else ""
    chosen = judge.fit_to_budget(item.name, item.domain, evidence.rank(results))
    key = evidence.fingerprint(chosen, judge.PROMPT_VERSION)
    if not chosen:
        return db.save_verdict(conn, company_id, run_id, key, _nothing_found(item, gaps_note))

    saved = _reusable(conn, company_id, key, chosen)
    if saved:
        # No LLM call. The rules are plain code, so they are applied again for free.
        chosen, key = saved["evidence"], saved["evidence_hash"]
        progress.say("judge", "Little has changed, so the saved scores still apply")
        log("      evidence (nearly) unchanged, reusing the model's saved scores (no LLM call)")
        base = {k: saved[k] for k in ("reasoning", "follow_up_question", "answer", "provider",
                                      "model", "usage")}
    else:
        progress.step("judging")
        scoring = f"The AI is scoring the {len(chosen)} strongest passages"
        progress.say("judge", scoring, "now")
        llm.on_wait = lambda seconds: progress.say(
            "judge", f"Waiting {seconds:.0f} s for the free AI model's rate limit" if seconds
            else scoring, "now")
        log(f"      judging {len(chosen)} snippets")
        reply = judge.ask(llm, item.name, item.domain, chosen)
        log(f"      judged by {reply.provider} {reply.model}, {reply.usage['total']} tokens")
        base = {
            "reasoning": reply.answer["reasoning"],
            "follow_up_question": reply.answer["follow_up_question"],
            "answer": reply.answer, "provider": reply.provider, "model": reply.model,
            "usage": {**reply.usage, "failed_attempts": reply.attempts},
        }
    site_was_read = any(r.kind == website.KIND and r.status == "ok" for r in results)
    checked = rubric.evaluate(base["answer"], chosen, site_was_read)
    if not saved:
        real = sum(len(c["citations"]) for side in checked["sides"].values()
                   for c in side["criteria"].values())
        total = real + len(checked["rejected_citations"])
        progress.say("judge", f"The AI scored {len(chosen)} passages")
        progress.say("quotes", f"{real} of {total} quotes checked word for word and found real")
    # No GitHub organisation is normal for most companies, so it must not lower the confidence.
    used = [r for r in results if not (r.kind == github.KIND and r.status == "empty")]
    trust = confidence.calculate(
        checked, base["answer"], chosen, [r.kind for r in used if r.status == "ok"],
        signals_used=len(used), website_was_guessed=bool(website_source),
    )
    return db.save_verdict(conn, company_id, run_id, key, {
        **base, **{k: checked[k] for k in ("verdict", "route", "score", "cap_reason")},
        "confidence": trust["value"],
        "details": {**{k: checked[k] for k in ("sides", "best_side", "rejected_citations")},
                    "gaps": gaps_note, "confidence": trust},
        "evidence": chosen, "prompt_version": judge.PROMPT_VERSION,
        "rubric_version": rubric.RUBRIC_VERSION,
    })


def _reusable(conn, company_id: int, key: str, chosen: list[dict]) -> dict | None:
    """A saved verdict whose scores still apply: same evidence, or only a small change to it."""
    exact = db.find_verdict(conn, company_id, key)
    if exact and exact["answer"]:
        return exact
    last = db.latest_verdict(conn, company_id)
    if not last or not last["answer"] or last["prompt_version"] != judge.PROMPT_VERSION:
        return None
    cited = {
        cite["id"] for side in ("data_partner", "buyer")
        for criterion in last["answer"][side].values() for cite in criterion["citations"]
    }
    return last if evidence.mostly_same(last["evidence"], chosen, cited) else None


def collect_signals(settings: Settings, name: str, domain: str,
                    progress: Progress) -> list[SignalResult]:
    def read_site() -> SignalResult:
        with open_browser(settings) as browser:
            return website.collect(browser, domain, progress)

    # The website goes first because it may link to the job board and GitHub. If it fails, jobs and
    # news still run on their own.
    site = isolated(website.KIND, read_site)
    boards, orgs = site.meta.get("job_boards", []), site.meta.get("github_orgs", [])
    _say_website(progress, site)
    progress.step("checking_sources")
    tasks = {
        jobs.KIND: lambda: jobs.collect(name, domain, boards),
        news.KIND: lambda: news.collect(name, domain),
    }
    if orgs:
        tasks[github.KIND] = lambda: github.collect(domain, orgs)
    with ThreadPoolExecutor(max_workers=3) as pool:
        others = {}
        for kind, work in tasks.items():
            progress.say(kind, f"Checking {SOURCES[kind]}", "now")
            others[pool.submit(isolated, kind, work)] = kind
        found = {}
        for future in as_completed(others):  # each one is reported as soon as it answers
            result = found[others[future]] = future.result()
            _say_source(progress, result)
        return [site, *(found[kind] for kind in tasks)]


SOURCES = {jobs.KIND: "job boards", news.KIND: "the news", github.KIND: "GitHub"}


def _count(number: int, thing: str) -> str:
    return f"{number:,} {thing}{'' if number == 1 else 's'}"


def _say_website(progress: Progress, site: SignalResult) -> None:
    pages = len(site.meta.get("pages", []))
    if site.status == "ok":
        text = f"Found {_count(len(site.snippets), 'passage')} on {_count(pages, 'page')}"
        progress.say("website", text)
    else:
        text = {"blocked": "The website does not allow automated visits",
                "empty": "The website has almost no readable text"}.get(
                    site.status, "The website could not be opened")
        progress.say("page0", text, "miss")


def _say_source(progress: Progress, r: SignalResult) -> None:
    where = SOURCES[r.kind].removeprefix("the ").capitalize().replace("Github", "GitHub")
    if r.status == "ok":
        progress.say(r.kind, f"{where}: {_count(len(r.snippets), 'finding')}")
    else:
        text = "nothing found" if r.status == "empty" else "no answer in time"
        progress.say(r.kind, f"{where}: {text}", "miss")


def _nothing_found(item: Work, gaps_note: str) -> dict:
    return {
        "verdict": "insufficient_evidence", "route": "none", "score": 0, "cap_reason": None,
        "confidence": 0,
        "reasoning": "None of the public sources returned anything usable, so there is "
                     "nothing to base a judgment on.",
        "follow_up_question": f"Is {item.domain} the right website for {item.name}?",
        "details": {"sides": {}, "best_side": None, "rejected_citations": [], "gaps": gaps_note},
        "evidence": [], "answer": {}, "provider": "none", "model": "none", "usage": {"total": 0},
        "prompt_version": judge.PROMPT_VERSION, "rubric_version": rubric.RUBRIC_VERSION,
    }
