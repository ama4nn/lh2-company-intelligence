"""A run: read the Sheet, claim each waiting company, and take it to a verdict.

Nothing that goes wrong with one company stops the others.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from app import confidence, db, evidence, find_website, judge, rubric
from app import sheet as sh
from app.browser import open_browser
from app.config import Settings, redact
from app.llm import LLM, LLMUnavailable
from app.sheet import Sheet, Work
from app.signals import SignalResult, github, isolated, jobs, news, website

MAX_FAILURES = 3


def run(conn, settings: Settings, sheet: Sheet, trigger: str, log=print) -> dict:
    run_id = db.start_run(conn, trigger)
    counts = {"done": 0, "pending": 0, "failed": 0, "skipped": 0, "needs_website": 0}
    try:
        read_at = db.now(conn)
        work = sheet.find_work()
        log(f"run {run_id}: {len(work)} companies waiting")
        llm = LLM(settings, log)
        for item in work[: settings.max_per_run]:
            if not item.domain:
                item = _find_domain(sheet, item, log)
                if not item:
                    counts["needs_website"] += 1
                    continue
            company_id = db.upsert_company(conn, item.domain, item.name, item.website_source)
            company = db.claim(conn, company_id, run_id, read_at, settings.claim_minutes)
            if not company:
                log(f"run {run_id}: {item.domain} skipped, another run has it")
                counts["skipped"] += 1
                continue
            counts[_one(conn, settings, llm, sheet, run_id, company, item, log)] += 1
    except Exception as exc:
        db.finish_run(conn, run_id, "failed", redact(f"{type(exc).__name__}: {exc}"), counts)
        raise
    db.finish_run(conn, run_id, "completed", summary=counts)
    log(f"run {run_id}: finished {counts}")
    return {"run_id": run_id, **counts}


def _find_domain(sheet: Sheet, item: Work, log) -> Work | None:
    """For a row with only a name: fill in its website, or ask the person for it."""
    try:
        domain, note = find_website.find(item.name)
        log(f"      {item.name}: {domain or 'no website'} ({note})")
        if not domain:
            sheet.update_nameless(item.name, {"Status": sh.NEEDS_WEBSITE, "Notes": note})
            return None
        sheet.update_nameless(item.name, {"Website": domain})
    except Exception as exc:  # the row is unchanged, so the next run tries again
        log(f"      {item.name}: lookup failed: {redact(exc, 160)}")
        return None
    return Work(item.name, domain, domain, note)


def _one(conn, settings, llm, sheet: Sheet, run_id, company, item: Work, log) -> str:
    """Process one claimed company. Always releases the claim and never raises."""
    log(f"run {run_id}: {item.domain} claimed")
    verdict = None
    try:
        if company["resume_from"] == "sync":
            verdict = db.latest_verdict(conn, company["id"])
            log("      verdict was already saved, only the Sheet write is left")
        else:
            sheet.update(item.domain, {"Status": sh.PROCESSING, "Notes": ""})
        if not verdict:
            reuse = company["resume_from"] == "judge"
            verdict = assess(conn, settings, llm, run_id, company["id"], item, reuse, log,
                             company["website_source"])
        sheet.update(item.domain, _verdict_cells(verdict, company["website_source"]))
    except LLMUnavailable as exc:
        log(f"      no LLM available, left {sh.PENDING}: {exc}")
        _try_update(sheet, item.domain, sh.PENDING, "Waiting for LLM capacity; retried next run")
        db.release(conn, company["id"], run_id, resume_from="judge", failed=False)
        return "pending"
    except Exception as exc:
        note = redact(f"{type(exc).__name__}: {exc}", 200)
        log(f"      failed: {note}")
        gave_up = company["failures"] + 1 >= MAX_FAILURES and not verdict
        _try_update(sheet, item.domain, sh.FAILED if gave_up else sh.PENDING, note)
        db.release(
            conn, company["id"], run_id, resume_from="sync" if verdict else None, failed=True
        )
        return "failed"
    db.release(conn, company["id"], run_id, resume_from=None, failed=False)
    log(f"      {verdict['verdict']} / {verdict['route']} / {verdict['score']} saved and synced")
    return "done"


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
           website_source: str | None = None) -> dict:
    """Signals -> evidence -> judge -> checked verdict, saving each step."""
    results = db.recent_signals(conn, company_id) if reuse_signals else []
    if results:
        log("      reusing the signals saved by the last run")
    else:
        results = collect_signals(settings, item.name, item.domain)
        for result in results:
            db.save_signal(conn, company_id, run_id, result)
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
        log("      evidence (nearly) unchanged, reusing the model's saved scores (no LLM call)")
        base = {k: saved[k] for k in ("reasoning", "follow_up_question", "answer", "provider",
                                      "model", "usage")}
    else:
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
    trust = confidence.calculate(
        checked, base["answer"], chosen, [r.kind for r in results if r.status == "ok"],
        website_was_guessed=bool(website_source),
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


def collect_signals(settings: Settings, name: str, domain: str) -> list[SignalResult]:
    def read_site() -> SignalResult:
        with open_browser(settings) as browser:
            return website.collect(browser, domain)

    # The website goes first because it may link to the job board and GitHub. If it fails, the
    # other three still run on their own.
    site = isolated(website.KIND, read_site)
    boards, orgs = site.meta.get("job_boards", []), site.meta.get("github_orgs", [])
    tasks = {
        jobs.KIND: lambda: jobs.collect(name, domain, boards),
        news.KIND: lambda: news.collect(name, domain),
        github.KIND: lambda: github.collect(name, domain, orgs),
    }
    with ThreadPoolExecutor(max_workers=3) as pool:
        others = [pool.submit(isolated, kind, work) for kind, work in tasks.items()]
        return [site, *(f.result() for f in others)]


def _nothing_found(item: Work, gaps_note: str) -> dict:
    return {
        "verdict": "insufficient_evidence", "route": "none", "score": 0, "cap_reason": None,
        "confidence": 0,
        "reasoning": "None of the four public signals returned anything usable, so there is "
                     "nothing to base a judgment on.",
        "follow_up_question": f"Is {item.domain} the right website for {item.name}?",
        "details": {"sides": {}, "best_side": None, "rejected_citations": [], "gaps": gaps_note},
        "evidence": [], "answer": {}, "provider": "none", "model": "none", "usage": {"total": 0},
        "prompt_version": judge.PROMPT_VERSION, "rubric_version": rubric.RUBRIC_VERSION,
    }
