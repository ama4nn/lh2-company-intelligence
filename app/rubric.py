"""What 'fit' means for LH2, and the arithmetic that turns scores into a verdict.

Fit = is this company worth LH2's outreach, as a source of valuable private data
(data_partner) or as a customer for data, environments and evaluations (buyer)?
The LLM only scores single criteria. Everything below is plain code.
"""

import re
import unicodedata

WEIGHTS = {
    "data_partner": {
        "private_data": 30, "vertical_match": 20, "depth": 20, "licensability": 20, "timing": 10,
    },
    "buyer": {
        "builds_ai": 30, "vertical_need": 20, "ai_scale": 20, "buys_outside": 20, "timing": 10,
    },
}
STRONG, PARTIAL = 70, 45
RUBRIC_VERSION = "r3"
LICENSABILITY_CAP = 1  # at or below this, a data_partner cannot be more than partial_fit
MIN_KNOWN_WEIGHT = 50  # below this, too much of the rubric is unanswered to make a call
MIN_QUOTE_CHARS = 12
LEVELS = ["not_fit", "partial_fit", "strong_fit"]


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    for fancy, plain in {"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"',
                         "\u2013": "-", "\u2014": "-", "\u2011": "-"}.items():
        text = text.replace(fancy, plain)
    return re.sub(r"\s+", " ", text).strip().lower()


def quote_is_real(quote: str, source: str) -> bool:
    wanted = _norm(quote).strip(" .\"'")
    return len(wanted) >= MIN_QUOTE_CHARS and wanted in _norm(source)


def evaluate(answer: dict, evidence: list[dict], site_was_read: bool) -> dict:
    """Check every citation, then compute side scores, route and verdict."""
    sources = {e["id"]: e for e in evidence}
    rejected, sides = [], {}
    for side, weights in WEIGHTS.items():
        points, known_weight, criteria = 0.0, 0, {}
        for name, weight in weights.items():
            item = answer[side][name]
            good = []
            for cite in item["citations"]:
                source = sources.get(cite["id"])
                if source and quote_is_real(cite["quote"], source["text"]):
                    good.append({**cite, "url": source["url"]})
                else:
                    why = "quote not in source" if source else "unknown evidence id"
                    rejected.append({"criterion": f"{side}.{name}", **cite, "why": why})
            # No verified quote means the claim is unproven, whatever score the model gave.
            known = bool(good)
            score = item["score"] if known else 0
            points += weight * score / 3
            known_weight += weight if known else 0
            criteria[name] = {
                "score": score, "model_score": item["score"], "weight": weight, "known": known,
                "reason": item["reason"], "citations": good,
            }
        sides[side] = {
            "total": round(points, 1), "known_weight": known_weight, "criteria": criteria,
        }

        level = _level(points)
        cap_reason = None
        if side == "data_partner":
            item = criteria["licensability"]
            if level == "strong_fit" and item["score"] <= LICENSABILITY_CAP:
                level = "partial_fit"
                why = item["reason"] if item["known"] else "no verified evidence that it can."
                cap_reason = (
                    f"data_partner capped at partial_fit: licensability is {item['score']}/3, and "
                    f"data LH2 cannot license is not a strong lead. {why}"
                )
        sides[side].update(level=level, cap_reason=cap_reason)

    # The better side decides. A cap on one side never lowers the other.
    best = max(sides, key=lambda s: (LEVELS.index(sides[s]["level"]), sides[s]["total"]))
    passing = [side for side in sides if sides[side]["level"] != "not_fit"]
    verdict = sides[best]["level"]
    route = "both" if len(passing) == 2 else best
    if not passing:
        route = "none"
        # Silence only counts against a company if we could read its own website. Otherwise both
        # sides need enough evidence before we may say it is not a fit.
        thin = min(d["known_weight"] for d in sides.values()) < MIN_KNOWN_WEIGHT
        if thin and not site_was_read:
            verdict = "insufficient_evidence"
    return {
        "verdict": verdict, "route": route, "score": sides[best]["total"], "best_side": best,
        "cap_reason": sides["data_partner"]["cap_reason"],
        "sides": sides, "rejected_citations": rejected,
    }


def _level(points: float) -> str:
    return "strong_fit" if points >= STRONG else "partial_fit" if points >= PARTIAL else "not_fit"
