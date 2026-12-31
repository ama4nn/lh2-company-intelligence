"""All SQL lives here. Unique keys plus upserts are what make reruns safe."""

from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.sheet import Saved, squash_spaces
from app.signals import SignalResult

CRASHED_AFTER = "5 minutes"  # no step takes this long without a sign of life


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


def heartbeat(conn, run_id: int) -> None:
    conn.execute("UPDATE runs SET heartbeat_at = now() WHERE id = %s", (run_id,))


def expire_runs(conn) -> None:
    """Mark runs whose worker died, so their companies are free for the next run."""
    conn.execute(
        """UPDATE runs SET status = 'failed', finished_at = now(),
             error = 'The worker stopped without finishing'
           WHERE status IN ('queued', 'running')
             AND GREATEST(started_at, heartbeat_at) < now() - %s::interval""",
        (CRASHED_AFTER,),
    )


def request_run(conn, trigger: str, cooldown_seconds: int) -> tuple[str, dict]:
    """Returns ('new', run), ('active', the run already going) or ('cooldown', {'seconds': n})."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(727402)")  # two clicks take turns
        expire_runs(conn)
        active = conn.execute(
            """SELECT * FROM runs WHERE status IN ('queued', 'running')
               ORDER BY id DESC LIMIT 1"""
        ).fetchone()
        if active:
            return "active", active
        recent = conn.execute(
            """SELECT %s - EXTRACT(EPOCH FROM now() - max(started_at))::int AS seconds FROM runs""",
            (cooldown_seconds,),
        ).fetchone()
        if (recent["seconds"] or 0) > 0:
            return "cooldown", recent
        return "new", conn.execute(
            "INSERT INTO runs (trigger, status) VALUES (%s, 'queued') RETURNING *", (trigger,)
        ).fetchone()


def runs_today(conn) -> int:
    """Runs of the last 24 hours that needed a worker. Those that found nothing to do are free."""
    return conn.execute(
        """SELECT count(*) AS n FROM runs WHERE started_at > now() - interval '24 hours'
             AND NOT (status = 'completed' AND summary = '{}')"""
    ).fetchone()["n"]


def get_run(conn, run_id: int) -> dict | None:
    return conn.execute("SELECT * FROM runs WHERE id = %s", (run_id,)).fetchone()


def current_run(conn) -> dict | None:
    """The run that is going now, or else the last one."""
    return conn.execute(
        """SELECT * FROM runs ORDER BY status IN ('queued', 'running') DESC, id DESC LIMIT 1"""
    ).fetchone()


def recent_runs(conn, limit: int = 8) -> list[dict]:
    return conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT %s", (limit,)).fetchall()


def busy_domains(conn) -> set[str]:
    """Companies that a live run is working on at this moment."""
    rows = conn.execute(
        """SELECT c.domain FROM companies c JOIN runs r ON r.id = c.claimed_by
           WHERE c.claimed_until > now() AND r.status = 'running'"""
    ).fetchall()
    return {r["domain"] for r in rows}


def saved_results(conn, max_failures: int) -> Saved:
    saved = Saved()
    for r in conn.execute(
        "SELECT c.domain, v.reasoning FROM verdicts v JOIN companies c ON c.id = v.company_id"
    ):
        saved.judged.add(r["domain"])
        saved.owners.setdefault(squash_spaces(r["reasoning"]), set()).add(r["domain"])
    failed = conn.execute("SELECT domain FROM companies WHERE failures >= %s", (max_failures,))
    saved.gave_up = {r["domain"] for r in failed}
    asked = conn.execute("SELECT key FROM queue WHERE state = 'needs_website'")
    saved.asked = {r["key"] for r in asked}
    return saved


def last_change(conn):
    """(now, when a run last changed anything), so the web app knows when to read the Sheet."""
    row = conn.execute(
        """SELECT clock_timestamp() AS now, GREATEST(
             (SELECT max(updated_at) FROM queue), (SELECT max(updated_at) FROM companies),
             (SELECT max(finished_at) FROM runs)) AS changed"""
    ).fetchone()
    return row["now"], row["changed"]


def save_queue(conn, run_id: int, waiting, stuck, leave_alone: set[str]) -> None:
    """Make the queue match the Sheet: waiting rows, stuck rows, and nothing that was removed."""
    with conn.transaction():
        conn.execute(
            "DELETE FROM queue WHERE key <> ALL(%s)",
            ([*(w.key for w in waiting), *(w.key for w in stuck), *leave_alone],),
        )
        for position, item in enumerate(waiting):
            conn.execute(
                """INSERT INTO queue (key, name, run_id, state, position)
                   VALUES (%s, %s, %s, 'queued', %s)
                   ON CONFLICT (key) DO UPDATE SET name = EXCLUDED.name, run_id = EXCLUDED.run_id,
                     state = 'queued', step = NULL, note = '', position = EXCLUDED.position,
                     started_at = NULL, updated_at = now()""",
                (item.key, item.name, run_id, position),
            )
        for item in stuck:
            conn.execute(
                """INSERT INTO queue (key, name, run_id, state, note) VALUES (%s, %s, %s, %s, %s)
                   ON CONFLICT (key) DO UPDATE SET name = EXCLUDED.name, run_id = EXCLUDED.run_id,
                     state = EXCLUDED.state, note = EXCLUDED.note, step = NULL,
                     started_at = NULL, updated_at = now()""",
                (item.key, item.name, run_id, item.state, item.note),
            )


def set_step(conn, run_id: int, key: str, step: str) -> None:
    conn.execute(
        """UPDATE queue SET state = 'in_progress', step = %s, run_id = %s, note = '',
             started_at = COALESCE(started_at, now()), updated_at = now() WHERE key = %s""",
        (step, run_id, key),
    )
    heartbeat(conn, run_id)


def set_queue_key(conn, old: str, new: str) -> None:
    """The website of a name-only row was found, so it is now tracked by its domain."""
    with conn.transaction():
        for table in ("queue", "activity"):
            conn.execute(f"DELETE FROM {table} WHERE key = %s", (new,))  # noqa: S608
            conn.execute(f"UPDATE {table} SET key = %s WHERE key = %s", (new, old))  # noqa: S608


def clear_activity(conn, key: str) -> None:
    conn.execute("DELETE FROM activity WHERE key = %s", (key,))
    conn.execute("DELETE FROM screenshots WHERE key = %s", (key,))


def save_activity(conn, key: str, topic: str, text: str, status: str) -> None:
    conn.execute(
        """INSERT INTO activity (key, topic, text, status) VALUES (%s, %s, %s, %s)
           ON CONFLICT (key, topic) DO UPDATE SET text = EXCLUDED.text, status = EXCLUDED.status""",
        (key, topic, text, status),
    )


def get_activity(conn, key: str) -> list[dict]:
    return conn.execute(
        "SELECT topic, text, status FROM activity WHERE key = %s ORDER BY id", (key,)
    ).fetchall()


def save_screenshot(conn, key: str, url: str, image: bytes) -> None:
    conn.execute(
        """INSERT INTO screenshots (key, url, image) VALUES (%s, %s, %s)
           ON CONFLICT (key) DO UPDATE SET url = EXCLUDED.url, image = EXCLUDED.image,
             taken_at = now()""",
        (key, url, image),
    )


def screenshot_info(conn, key: str) -> dict | None:
    return conn.execute(
        """SELECT url, (EXTRACT(EPOCH FROM taken_at) * 1000)::bigint AS version
           FROM screenshots WHERE key = %s""",
        (key,),
    ).fetchone()


def get_screenshot(conn, key: str) -> bytes | None:
    row = conn.execute("SELECT image FROM screenshots WHERE key = %s", (key,)).fetchone()
    return bytes(row["image"]) if row else None


def additions_today(conn) -> int:
    return conn.execute(
        "SELECT count(*) AS n FROM additions WHERE added_at > now() - interval '24 hours'"
    ).fetchone()["n"]


def save_counts(conn, run_id: int, counts: dict) -> None:
    conn.execute("UPDATE runs SET summary = %s WHERE id = %s", (Jsonb(counts), run_id))


def stop_waiting(conn, key: str, state: str, note: str) -> None:
    conn.execute(
        """UPDATE queue SET state = %s, note = %s, step = NULL, started_at = NULL,
             updated_at = now() WHERE key = %s""",
        (state, note, key),
    )


def leave_queue(conn, key: str) -> None:
    conn.execute("DELETE FROM queue WHERE key = %s", (key,))


def overview(conn) -> list[dict]:
    """Everything known about every company, whether or not it is still in the Sheet."""
    return conn.execute(
        """WITH latest AS (
             SELECT DISTINCT ON (c.id) c.domain, c.name, v.verdict, v.route, v.score,
               v.confidence, v.updated_at
             FROM companies c JOIN verdicts v ON v.company_id = c.id
             ORDER BY c.id, v.updated_at DESC, v.id DESC)
           SELECT COALESCE(q.key, l.domain) AS key, COALESCE(q.name, l.name) AS name,
             COALESCE(q.state, 'done') AS state, q.step, q.note,
             EXTRACT(EPOCH FROM now() - q.started_at)::int AS elapsed_seconds,
             r.status IN ('queued', 'running') AS run_is_active,
             l.verdict, l.route, l.score, l.confidence, l.updated_at
           FROM queue q LEFT JOIN runs r ON r.id = q.run_id
             FULL JOIN latest l ON l.domain = q.key
           ORDER BY q.position, l.updated_at DESC, key"""
    ).fetchall()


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
             AND (claimed_until IS NULL OR claimed_until < now()
               OR NOT EXISTS (SELECT 1 FROM runs WHERE id = claimed_by AND status = 'running'))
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


def drop_other_signals(conn, company_id: int, kinds: list[str]) -> None:
    """Remove what an earlier run saved for a source that is not checked for this company."""
    conn.execute("DELETE FROM signals WHERE company_id = %s AND kind <> ALL(%s)",
                 (company_id, kinds))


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
