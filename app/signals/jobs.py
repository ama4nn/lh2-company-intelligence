"""Signal 2: open roles from the public job-board APIs of Greenhouse, Lever and Ashby.

Hiring shows what a company is investing in now. If its website links to a board we use that.
Otherwise we guess the board name, and accept the guess only if the board is clearly theirs.
"""

import re
from collections import Counter

from app.http import FetchError, get_json
from app.signals import SignalResult, Snippet, core_name, mentions, squash

KIND = "jobs"
LINK_PATTERNS = {
    "greenhouse": r"(?:job-boards|boards)(?:\.eu)?\.greenhouse\.io/"
    r"(?:embed/job_board(?:/js)?\?for=)?([A-Za-z0-9_-]+)",
    "lever": r"jobs\.lever\.co/([A-Za-z0-9_.-]+)",
    "ashby": r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)",
}
RELEVANT_RE = re.compile(
    r"\bai\b|machine learning|\bml\b|data|research|annotat|label|evaluat|clinical|privacy|legal"
    r"|partnership|compliance|scientist",
    re.I,
)


def find_boards(html: str) -> list[list[str]]:
    found = []
    for provider, pattern in LINK_PATTERNS.items():
        for slug in re.findall(pattern, html):
            pair = [provider, slug]
            if slug.lower() not in ("embed", "v1") and pair not in found:
                found.append(pair)
    return found[:3]


def collect(name: str, domain: str, boards: list[list[str]]) -> SignalResult:
    errors = []
    guess = domain.split(".")[0]
    guesses = [[p, guess] for p in LINK_PATTERNS]
    for confirmed, options in ((True, boards), (False, guesses)):
        for provider, slug in options:
            try:
                jobs = _fetch(provider, slug)
            except FetchError as exc:
                errors.append(f"{provider}: {exc}")
                continue
            if jobs and (confirmed or _is_theirs(name, domain, provider, slug, jobs)):
                return _summarize(name, provider, slug, jobs, confirmed)
    if len(errors) >= len(guesses):
        return SignalResult(KIND, "error", error="; ".join(errors))
    return SignalResult(KIND, "empty", error="no public Greenhouse, Lever or Ashby board found")


def _fetch(provider: str, slug: str) -> list[dict]:
    if provider == "greenhouse":
        data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs") or {}
        return [
            {"title": j["title"], "team": "", "place": (j.get("location") or {}).get("name", ""),
             "date": (j.get("first_published") or j.get("updated_at") or "")[:10],
             "url": j["absolute_url"], "text": j.get("company_name", "")}
            for j in data.get("jobs", [])
        ]
    if provider == "lever":
        data = get_json(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"}) or []
        return [
            {"title": j["text"], "team": (j.get("categories") or {}).get("team") or "",
             "place": (j.get("categories") or {}).get("location") or "", "date": "",
             "url": j["hostedUrl"], "text": j.get("descriptionPlain") or ""}
            for j in data
        ]
    data = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}") or {}
    return [
        {"title": j["title"], "team": j.get("department") or "", "place": j.get("location") or "",
         "date": (j.get("publishedAt") or "")[:10], "url": j["jobUrl"],
         "text": j.get("descriptionPlain") or j.get("descriptionHtml") or ""}
        for j in data.get("jobs", []) if j.get("isListed", True)
    ]


def _is_theirs(name: str, domain: str, provider: str, slug: str, jobs: list[dict]) -> bool:
    if provider == "greenhouse":
        board = get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}") or {}
        return core_name(board.get("name", "")) in (core_name(name), squash(domain))
    # Lever and Ashby do not give a company name. A short common word could be anyone's board,
    # so the job text has to mention the company's own web address.
    return any(mentions(domain, j["text"]) for j in jobs)


def _summarize(name, provider, slug, jobs, confirmed) -> SignalResult:
    board_url = {
        "greenhouse": f"https://boards.greenhouse.io/{slug}",
        "lever": f"https://jobs.lever.co/{slug}",
        "ashby": f"https://jobs.ashbyhq.com/{slug}",
    }[provider]
    teams = Counter(j["team"] for j in jobs if j["team"]).most_common(6)
    summary = f"{name} has {len(jobs)} open roles on its public {provider.title()} job board"
    if teams:
        summary += ". Largest teams: " + ", ".join(f"{t} ({n})" for t, n in teams)
    relevant = [j for j in jobs if RELEVANT_RE.search(f"{j['title']} {j['team']}")]
    relevant.sort(key=lambda j: (j["date"], j["title"]), reverse=True)
    snippets = [Snippet(summary, board_url, KIND)]
    seen = set()
    for job in relevant:
        if job["title"] in seen or len(seen) >= 8:
            continue
        seen.add(job["title"])
        parts = [f"Open role: {job['title']}", job["team"], job["place"],
                 f"posted {job['date']}" if job["date"] else ""]
        snippets.append(Snippet(" | ".join(p for p in parts if p), job["url"], KIND))
    return SignalResult(KIND, "ok", snippets, meta={
        "provider": provider, "board": slug, "open_roles": len(jobs),
        "relevant_roles": len(relevant), "linked_from_site": confirmed,
    })
