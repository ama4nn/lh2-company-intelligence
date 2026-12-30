"""All SQL lives here. Unique keys plus upserts are what make reruns safe."""

from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.signals import SignalResult


def connect(url: str) -> psycopg.Connection:
    # autocommit: each finished step is saved at once, so a crash loses only the current step.
    return psycopg.connect(url, autocommit=True, row_factory=dict_row, connect_timeout=30)


def migrate(conn: psycopg.Connection) -> None:
    # The lock makes two runs that start together take turns here.
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(727401)")
        conn.execute((Path(__file__).parent / "schema.sql").read_text(encoding="utf-8"))


def now(conn):
    return conn.execute("SELECT clock_timestamp() AS t").fetchone()["t"]


def start_run(conn, trigger: str) -> int:
    """Take over the oldest run queued by the web app, or create a new one."""
    queued = conn.execute(
        """UPDATE runs SET status = 'running', started_at = now() WHERE id = (
             SELECT id FROM runs WHERE status = 'queued' ORDER BY id LIMIT 1
             FOR UPDATE SKIP LOCKED)
           RETURNING id"""
    ).fetchone()
    if queued:
        return queued["id"]
    return conn.execute(
        "INSERT INTO runs (trigger) VALUES (%s) RETURNING id", (trigger,)
    ).fetchone()["id"]


def request_run(conn, trigger: str, cooldown_seconds: int) -> tuple[str, dict | None]:
    """Returns ('new', run), ('active', the run already going) or ('cooldown', None)."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(727402)")  # two clicks take turns
        conn.execute(
            """UPDATE runs SET status = 'failed', finished_at = now(),
                 error = 'stopped without finishing'
               WHERE status IN ('queued', 'running') AND started_at < now() - interval '20 min'"""
        )
        active = conn.execute(
            """SELECT * FROM runs WHERE status IN ('queued', 'running')
               ORDER BY id DESC LIMIT 1"""
        ).fetchone()
        if active:
            return "active", active
        recent = conn.execute(
            "SELECT 1 FROM runs WHERE started_at > now() - make_interval(secs => %s) LIMIT 1",
            (cooldown_seconds,),
        ).fetchone()
        if recent:
            return "cooldown", None
        return "new", conn.execute(
            "INSERT INTO runs (trigger, status) VALUES (%s, 'queued') RETURNING *", (trigger,)
        ).fetchone()


def get_run(conn, run_id: int) -> dict | None:
    return conn.execute("SELECT * FROM runs WHERE id = %s", (run_id,)).fetchone()


def recent_runs(conn, limit: int = 8) -> list[dict]:
    return conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT %s", (limit,)).fetchall()


def list_companies(conn) -> list[dict]:
    """Every judged company with its latest verdict, newest first."""
    return conn.execute(
        """SELECT * FROM (
             SELECT DISTINCT ON (c.id) c.domain, c.name, v.verdict, v.route, v.score,
               v.confidence, v.updated_at
             FROM companies c JOIN verdicts v ON v.company_id = c.id
             ORDER BY c.id, v.updated_at DESC, v.id DESC) latest
           ORDER BY updated_at DESC LIMIT 500"""
    ).fetchall()


def get_company(conn, domain: str) -> dict | None:
    company = conn.execute("SELECT * FROM companies WHERE domain = %s", (domain,)).fetchone()
    if not company:
        return None
    signals = conn.execute(
        """SELECT kind, status, error, fetched_at,
             jsonb_array_length(payload->'snippets') AS snippets
           FROM signals WHERE company_id = %s ORDER BY kind""",
        (company["id"],),
    ).fetchall()
    return {"company": company, "signals": signals, "verdict": latest_verdict(conn, company["id"])}


def finish_run(conn, run_id: int, status: str, error: str | None = None, summary=None) -> None:
    conn.execute(
        """UPDATE runs SET status = %s, error = %s, summary = %s, finished_at = now()
           WHERE id = %s""",
        (status, error, Jsonb(summary or {}), run_id),
    )


def claim(conn, company_id: int, run_id: int, sheet_read_at, minutes: int) -> dict | None:
    """Take the company for this run, or return None if another run has it or just finished it.

    It is a single UPDATE, so Postgres guarantees that only one of two overlapping runs wins.
    """
    return conn.execute(
        """UPDATE companies
           SET claimed_by = %(run)s, claimed_until = now() + make_interval(mins => %(minutes)s)
           WHERE id = %(id)s
             AND (claimed_until IS NULL OR claimed_until < now())
             AND (finished_at IS NULL OR finished_at < %(read_at)s)
           RETURNING *""",
        {"run": run_id, "minutes": minutes, "id": company_id, "read_at": sheet_read_at},
    ).fetchone()


def release(conn, company_id: int, run_id: int, *, resume_from: str | None, failed: bool) -> None:
    """Only the run that holds the claim can release it."""
    conn.execute(
        """UPDATE companies SET claimed_by = NULL, claimed_until = NULL, finished_at = now(),
             updated_at = now(), resume_from = %s,
             failures = CASE WHEN %s THEN failures + 1 ELSE 0 END
           WHERE id = %s AND claimed_by = %s""",
        (resume_from, failed, company_id, run_id),
    )


def recent_signals(conn, company_id: int, hours: int = 6) -> list[SignalResult]:
    rows = conn.execute(
        """SELECT * FROM signals WHERE company_id = %s
           AND fetched_at > now() - make_interval(hours => %s) ORDER BY kind""",
        (company_id, hours),
    ).fetchall()
    return [SignalResult.from_row(r) for r in rows]


def latest_verdict(conn, company_id: int) -> dict | None:
    return conn.execute(
        "SELECT * FROM verdicts WHERE company_id = %s ORDER BY updated_at DESC, id DESC LIMIT 1",
        (company_id,),
    ).fetchone()


def upsert_company(conn, domain: str, name: str, website_source: str | None = None) -> int:
    return conn.execute(
        """INSERT INTO companies (domain, name, website_source) VALUES (%s, %s, %s)
           ON CONFLICT (domain) DO UPDATE SET name = EXCLUDED.name, updated_at = now(),
             website_source = COALESCE(EXCLUDED.website_source, companies.website_source)
           RETURNING id""",
        (domain, name, website_source),
    ).fetchone()["id"]


def save_signal(conn, company_id: int, run_id: int, r: SignalResult) -> None:
    conn.execute(
        """INSERT INTO signals (company_id, kind, run_id, status, payload, error, duration_ms)
           VALUES (%s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (company_id, kind) DO UPDATE SET
             run_id = EXCLUDED.run_id, status = EXCLUDED.status, payload = EXCLUDED.payload,
             error = EXCLUDED.error, duration_ms = EXCLUDED.duration_ms, fetched_at = now()""",
        (company_id, r.kind, run_id, r.status, Jsonb(r.payload()), r.error, r.duration_ms),
    )


def find_verdict(conn, company_id: int, evidence_hash: str) -> dict | None:
    return conn.execute(
        "SELECT * FROM verdicts WHERE company_id = %s AND evidence_hash = %s",
        (company_id, evidence_hash),
    ).fetchone()


def save_verdict(conn, company_id: int, run_id: int, evidence_hash: str, row: dict) -> dict:
    return conn.execute(
        """INSERT INTO verdicts (company_id, run_id, evidence_hash, verdict, route, score,
             confidence, cap_reason, reasoning, follow_up_question, details, evidence, answer,
             provider, model, prompt_version, rubric_version, usage)
           VALUES (%(company_id)s, %(run_id)s, %(evidence_hash)s, %(verdict)s, %(route)s, %(score)s,
             %(confidence)s, %(cap_reason)s, %(reasoning)s, %(follow_up_question)s, %(details)s,
             %(evidence)s, %(answer)s, %(provider)s, %(model)s, %(prompt_version)s,
             %(rubric_version)s, %(usage)s)
           ON CONFLICT (company_id, evidence_hash) DO UPDATE SET
             run_id = EXCLUDED.run_id, verdict = EXCLUDED.verdict, route = EXCLUDED.route,
             score = EXCLUDED.score, confidence = EXCLUDED.confidence,
             cap_reason = EXCLUDED.cap_reason, details = EXCLUDED.details,
             rubric_version = EXCLUDED.rubric_version, updated_at = now()
           RETURNING *""",
        {
            **row, "company_id": company_id, "run_id": run_id, "evidence_hash": evidence_hash,
            **{k: Jsonb(row[k]) for k in ("details", "evidence", "answer", "usage")},
        },
    ).fetchone()
