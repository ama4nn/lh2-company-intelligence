"""Signal 4: how much of the company's code is already public.

For LH2 this cuts both ways: public code shows real engineering, but code anyone can already
download is worth less as licensed data.
"""

import os
import re
from collections import Counter

from app.http import get_json
from app.signals import SignalResult, Snippet

KIND = "github"
NOT_ORGS = {"features", "about", "login", "sponsors", "topics", "orgs", "apps", "marketplace",
            "pricing", "security", "customer-stories", "enterprise", "site"}


def find_orgs(html: str) -> list[str]:
    counts = Counter(re.findall(r"https?://(?:www\.)?github\.com/([A-Za-z0-9-]+)", html))
    return [org for org, _ in counts.most_common() if org.lower() not in NOT_ORGS][:3]


def collect(name: str, domain: str, linked: list[str]) -> SignalResult:
    guesses = [domain.split(".")[0], domain.replace(".", "-")]
    for login in dict.fromkeys([*linked, *guesses]):
        org = _api(f"/orgs/{login}")
        if org and _is_theirs(org, domain):
            return _summarize(org)
    return SignalResult(KIND, "empty", error="no GitHub organisation that links to this domain")


def _is_theirs(org: dict, domain: str) -> bool:
    """A site can link to anyone's GitHub, so the organisation has to point back to the domain."""
    text = f"{org.get('blog') or ''} {org.get('email') or ''}".lower()
    return bool(re.search(rf"(^|[/@.\s]){re.escape(domain)}($|[/\s:?])", text))


def _summarize(org: dict) -> SignalResult:
    login, url = org["login"], org["html_url"]
    repos = _api(f"/orgs/{login}/repos", {"sort": "pushed", "per_page": 100}) or []
    own = [r for r in repos if not r["fork"] and not r["archived"]]
    top = sorted(own, key=lambda r: r["stargazers_count"], reverse=True)[:3]
    languages = Counter(r["language"] for r in own if r["language"]).most_common(3)
    first = (
        f"GitHub organisation {login} has {org['public_repos']} public repositories; of the "
        f"{len(repos)} most recent, {len(repos) - len(own)} are forks or archived"
    )
    snippets = [Snippet(first, url, KIND)]
    if languages:
        langs = ", ".join(f"{lang} ({n})" for lang, n in languages)
        snippets.append(Snippet(f"Main languages in public repositories: {langs}", url, KIND))
    for r in top:
        about = " ".join((r["description"] or "no description").split())[:160]
        snippets.append(Snippet(
            f"Public repository {r['name']} ({r['stargazers_count']} stars, last updated "
            f"{r['pushed_at'][:10]}): {about}", r["html_url"], KIND,
        ))
    return SignalResult(KIND, "ok", snippets, meta={
        "org": login, "public_repos": org["public_repos"],
    })


def _api(path: str, params: dict | None = None):
    token = os.getenv("GITHUB_TOKEN", "").strip()  # optional: raises 60 requests/hour to 5,000
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return get_json(f"https://api.github.com{path}", params=params, headers=headers)
