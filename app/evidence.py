"""Chooses which snippets the LLM sees. Done in code, so it is free, fast and repeatable."""

import hashlib
import re
from collections import Counter

from app.signals import SignalResult, Snippet

MAX_SNIPPET = 420
MAX_PER_PAGE = 12
MAX_PER_KIND = {"website": 45, "jobs": 7, "news": 7, "github": 5}

# Words that suggest a snippet helps answer a rubric question.
TOPICS = {
    "private_data": r"\bdata(set|base)?s?\b|record|transaction|document|image|scan|recording|"
    r"claim|log|archive|million|billion|proprietary",
    "vertical": r"software|developer|code|hospital|clinical|patient|health|medical|radiolog|bank|"
    r"financ|legal|contract|insur|audio|voice|speech|call|workflow|operation|logistic|support",
    "depth": r"\d[\d,.]*\s?(\+|k\b|m\b|million|billion|crore|lakh|countries|customers|sites|"
    r"hospitals|users|years)|since (19|20)\d\d|founded|worldwide",
    "licensability": r"privacy|consent|gdpr|hipaa|soc ?2|iso ?27001|own(s|ership)?\b|de-?identif|"
    r"anonymi|third part|partner|compliance|processor|controller|solely|on behalf|your data",
    "buyer": r"\bai\b|machine learning|\bmodels?\b|\bagents?\b|train(ing|ed)|fine-?tun|"
    r"evaluat|benchmark|\bllms?\b|deep learning|research",
    "timing": r"launch|rais(ed|es)|funding|series [a-f]\b|acqui|announce|expan|partnership|"
    r"hiring|new\b|202[5-7]",
}
# Animated counters leave their starting value behind: "200K+ 0K+ years" means "200K+ years".
COUNTER_RE = re.compile(r"(?<=\+) 0[KMB]?\+(?= )")
NOISE_RE = re.compile(r"cookie|subscribe|newsletter|all rights reserved|©|sign in|log in", re.I)


def rank(results: list[SignalResult]) -> list[Snippet]:
    """Best snippets first, taking topics in turn so no single topic fills the prompt."""
    # Fixed order, so fresh and reloaded signals give the same choice (and the same cache key).
    results = sorted(results, key=lambda r: list(MAX_PER_KIND).index(r.kind))
    pool = [s for r in results if r.status == "ok" for s in r.snippets]
    pool = [s for s in pool if not NOISE_RE.search(s.text)]
    ranked = {
        topic: sorted(
            ((_score(pattern, s.text), -i) for i, s in enumerate(pool)), reverse=True
        )
        for topic, pattern in TOPICS.items()
    }
    # Always include each signal's opening lines: what the company does, how many roles, etc.
    order = []
    for kind, lead in (("website", 3), ("jobs", 3), ("news", 4), ("github", 2)):
        order += [i for i, s in enumerate(pool) if s.kind == kind][:lead]
    for depth in range(len(pool)):
        for topic in TOPICS:
            score, neg_index = ranked[topic][depth]
            if score > 0:
                order.append(-neg_index)

    chosen: list[Snippet] = []
    per_page: Counter[str] = Counter()
    per_kind: Counter[str] = Counter()
    for index in dict.fromkeys(order):
        source = pool[index]
        text = COUNTER_RE.sub("", source.text)[:MAX_SNIPPET]
        if per_page[source.url] >= MAX_PER_PAGE:
            continue
        if per_kind[source.kind] >= MAX_PER_KIND[source.kind]:
            continue
        if any(text in c.text or c.text in text for c in chosen):
            continue
        per_page[source.url] += 1
        per_kind[source.kind] += 1
        chosen.append(Snippet(text, source.url, source.kind))
    return chosen


def _score(pattern: str, text: str) -> float:
    """Count different matching words, so one repeated word or a tiny fragment cannot win."""
    distinct = {m.group(0).lower() for m in re.finditer(pattern, text, re.I)}
    return len(distinct) / (1 + max(len(text), 120) / 300)


def number(snippets: list[Snippet]) -> list[dict]:
    """Give each snippet the ID the model must cite, grouped by page."""
    ordered = sorted(snippets, key=lambda s: (s.kind, s.url))
    return [
        {"id": f"E{n}", "text": s.text, "url": s.url, "kind": s.kind}
        for n, s in enumerate(ordered, 1)
    ]


def mostly_same(old: list[dict], new: list[dict], cited: set[str]) -> bool:
    """True if a page only changed a little, so the model's saved scores still hold.

    Every snippet the old verdict quoted must still be there, and at least 85% of all snippets
    must match. Without this, one new sentence on a page could move a score for no good reason.
    """
    before, after = {e["text"] for e in old}, {e["text"] for e in new}
    if not before or not after:
        return False
    proof = {e["text"] for e in old if e["id"] in cited}
    return proof <= after and len(before & after) / len(before | after) >= 0.85


def fingerprint(evidence: list[dict], *versions: str) -> str:
    """Same evidence and same prompt version give the same key, so the LLM call can be skipped."""
    lines = sorted(f"{e['kind']}|{e['url']}|{e['text']}" for e in evidence)
    return hashlib.sha256("\n".join([*versions, *lines]).encode()).hexdigest()
