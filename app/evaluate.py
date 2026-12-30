"""Compares the pipeline with labels a person wrote first: python -m app.cli evaluate labels.csv

It refuses to start until every company is labelled. Otherwise the person might see the AI's
answer before giving their own, and the comparison would mean nothing.
"""

import csv
from pathlib import Path

from app import db, pipeline
from app.llm import LLM, LLMUnavailable
from app.netguard import normalize_domain
from app.sheet import Work

ROUTES = {"data_partner", "buyer", "both", "none"}
VERDICTS = {"strong_fit", "partial_fit", "not_fit", "insufficient_evidence"}
LICENSABILITY = "Licensability (0-3)"


def read_labels(path: str) -> list[dict]:
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        rows = [{k: (v or "").strip() for k, v in row.items() if k} for row in csv.DictReader(f)]
    problems = [
        row["Company"] for row in rows
        if row["Route"].lower() not in ROUTES or row["Verdict"].lower() not in VERDICTS
        or row[LICENSABILITY] not in {"0", "1", "2", "3"}
    ]
    if problems:
        raise ValueError(f"Not labelled yet, or not a listed value: {', '.join(problems)}")
    return rows


def compare(label: dict, verdict: dict) -> dict:
    sides = verdict["details"]["sides"]
    theirs = sides["data_partner"]["criteria"]["licensability"]["score"] if sides else 0
    return {
        "company": label["Company"],
        "verdict": (label["Verdict"].lower(), verdict["verdict"]),
        "route": (label["Route"].lower(), verdict["route"]),
        "licensability": (int(label[LICENSABILITY]), theirs),
        "confidence": float(verdict["confidence"]),
    }


def summarize(results: list[dict]) -> str:
    total = len(results)
    same = {k: sum(r[k][0] == r[k][1] for r in results) for k in ("verdict", "route")}
    near = sum(abs(r["licensability"][0] - r["licensability"][1]) <= 1 for r in results)
    lines = [
        f"Verdict agrees: {same['verdict']}/{total}",
        f"Route agrees: {same['route']}/{total}",
        f"Licensability within 1 point: {near}/{total}", "",
        "| Company | Verdict: person / AI | Route: person / AI | Licensability | Confidence |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {r['company']} | {r['verdict'][0]} / {r['verdict'][1]} "
        f"| {r['route'][0]} / {r['route'][1]} "
        f"| {r['licensability'][0]} / {r['licensability'][1]} | {r['confidence']} |"
        for r in results
    ]
    return "\n".join(lines)


def run(conn, settings, path: str, log=print) -> str:
    labels = read_labels(path)
    run_id = db.start_run(conn, "evaluate")
    llm, results = LLM(settings, log), []
    for label in labels:
        item = Work(label["Company"], label["Website"], normalize_domain(label["Website"]))
        company_id = db.upsert_company(conn, item.domain, item.name)
        log(f"{item.name}")
        try:
            verdict = pipeline.assess(conn, settings, llm, run_id, company_id, item, True, log)
        except LLMUnavailable as exc:
            log(f"      skipped, no LLM available: {exc}")
            continue
        results.append(compare(label, verdict))
    db.finish_run(conn, run_id, "completed", summary={"compared": len(results)})
    return summarize(results)
