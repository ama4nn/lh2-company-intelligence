"""How far to trust a verdict, from 0 to 1. Plain arithmetic, never the model's own opinion.

Four parts are averaged by weight, then hard limits apply for the weaknesses that matter most.
"""

import re

from app.rubric import PARTIAL, STRONG

PARTS = {
    "coverage": 0.35,  # how much of the rubric has checked evidence
    "sources": 0.25,   # how many of the signals that apply to this company worked
    "quotes": 0.20,    # how many of the model's quotes and numbers were real
    "margin": 0.20,    # how far the score is from the nearest verdict boundary
}


def calculate(checked: dict, answer: dict, evidence: list[dict], signals_ok: list[str],
              signals_used: int, website_was_guessed: bool) -> dict:
    side = checked["sides"][checked["best_side"]]
    site_read = "website" in signals_ok
    coverage = side["known_weight"] / 100
    if checked["verdict"] == "not_fit" and site_read:
        coverage = max(coverage, 0.6)  # silence on a site we did read is itself some evidence

    valid = sum(len(c["citations"]) for s in checked["sides"].values()
                for c in s["criteria"].values())
    invented = unsupported_numbers(answer, evidence)
    bad = len(checked["rejected_citations"]) + len(invented)
    distance = min(abs(side["total"] - PARTIAL), abs(side["total"] - STRONG))
    parts = {
        "coverage": coverage,
        "sources": len(signals_ok) / signals_used,
        "quotes": valid / (valid + bad) if valid + bad else 0.0,
        "margin": min(distance / 15, 1.0),
    }
    value = sum(PARTS[name] * part for name, part in parts.items())

    cited = {e["kind"] for e in evidence for s in checked["sides"].values()
             for c in s["criteria"].values() for q in c["citations"] if q["id"] == e["id"]}
    limits = []
    if checked["verdict"] == "insufficient_evidence":
        limits.append((0.30, "there is too little evidence to judge"))
    if not site_read:
        limits.append((0.50, "the company's own website could not be read"))
    if website_was_guessed:
        limits.append((0.70, "the website was found automatically"))
    if len(cited) < 2:
        limits.append((0.75, "all the proof comes from one kind of source"))
    applied = [reason for limit, reason in sorted(limits) if value > limit]
    value = min([value, *(limit for limit, _ in limits)])
    return {
        "value": round(value, 2), "label": label(value),
        "parts": {k: round(v, 2) for k, v in parts.items()},
        "limits": applied, "unsupported_numbers": invented,
    }


def label(value: float) -> str:
    return "high" if value >= 0.75 else "medium" if value >= 0.5 else "low"


def unsupported_numbers(answer: dict, evidence: list[dict]) -> list[str]:
    """Numbers in the model's own sentences that appear nowhere in the evidence."""
    source = _digits(" ".join(e["text"] for e in evidence)).lower()
    texts = [answer["reasoning"]]
    texts += [c["reason"] for side in ("data_partner", "buyer") for c in answer[side].values()]
    # Single digits are skipped (usually counts), and "12 months" comes from our own rubric.
    found = re.findall(r"(?<![\w.])\d[\d,.]*\d(?! months)", " ".join(texts))
    return sorted({n for n in found if not _appears(_digits(n), source)})


def _appears(number: str, source: str) -> bool:
    # The page may say 200K where the model writes 200,000.
    return number in source or (number.endswith("000") and f"{number[:-3]}k" in source)


def _digits(text: str) -> str:
    return re.sub(r"(?<=\d),(?=\d)", "", text)
