-- Safe to run on every start.
CREATE TABLE IF NOT EXISTS companies (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    domain      text NOT NULL UNIQUE,          -- one record per company, however often it is added
    name        text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS runs (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    trigger     text NOT NULL,
    status      text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'completed', 'failed')),
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    error       text
);

-- Latest result per company and signal. A rerun updates the row instead of adding one.
CREATE TABLE IF NOT EXISTS signals (
    company_id  bigint NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    kind        text NOT NULL,
    run_id      bigint REFERENCES runs(id) ON DELETE SET NULL,
    status      text NOT NULL CHECK (status IN ('ok', 'empty', 'blocked', 'error')),
    payload     jsonb NOT NULL DEFAULT '{}',
    error       text,
    duration_ms integer NOT NULL DEFAULT 0,
    fetched_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, kind)
);

-- One verdict per distinct set of evidence. Each keeps the exact evidence it was based on.
CREATE TABLE IF NOT EXISTS verdicts (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id         bigint NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    run_id             bigint REFERENCES runs(id) ON DELETE SET NULL,
    evidence_hash      text NOT NULL,
    verdict            text NOT NULL CHECK (verdict IN
                         ('strong_fit', 'partial_fit', 'not_fit', 'insufficient_evidence')),
    route              text NOT NULL CHECK (route IN ('data_partner', 'buyer', 'both', 'none')),
    score              numeric(4, 1) NOT NULL,
    confidence         numeric(3, 2),           -- calculated from stage 3 onwards
    reasoning          text NOT NULL,
    follow_up_question text NOT NULL,
    details            jsonb NOT NULL,
    evidence           jsonb NOT NULL,
    provider           text NOT NULL,
    model              text NOT NULL,
    prompt_version     text NOT NULL,
    usage              jsonb NOT NULL,
    created_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (company_id, evidence_hash)
);

-- Stage 2: row claiming, retries and Sheet sync.
ALTER TABLE companies ADD COLUMN IF NOT EXISTS claimed_by    bigint;      -- run working on it now
ALTER TABLE companies ADD COLUMN IF NOT EXISTS claimed_until timestamptz; -- a crashed claim expires
ALTER TABLE companies ADD COLUMN IF NOT EXISTS finished_at   timestamptz;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS failures      integer NOT NULL DEFAULT 0;
-- 'judge': signals saved, waiting for an LLM. 'sync': verdict saved, Sheet write still needed.
ALTER TABLE companies ADD COLUMN IF NOT EXISTS resume_from   text;

ALTER TABLE runs ADD COLUMN IF NOT EXISTS summary jsonb NOT NULL DEFAULT '{}';

ALTER TABLE verdicts ADD COLUMN IF NOT EXISTS cap_reason     text;
ALTER TABLE verdicts ADD COLUMN IF NOT EXISTS rubric_version text;
ALTER TABLE verdicts ADD COLUMN IF NOT EXISTS answer         jsonb;  -- the model's raw scores
ALTER TABLE verdicts ADD COLUMN IF NOT EXISTS updated_at     timestamptz NOT NULL DEFAULT now();
-- How we found the website, when the row had only a name. NULL means a person gave it.
ALTER TABLE companies ADD COLUMN IF NOT EXISTS website_source text;

-- Stage 4: the web app queues a run, and the worker picks it up.
ALTER TABLE runs DROP CONSTRAINT IF EXISTS runs_status_check;
ALTER TABLE runs ADD CONSTRAINT runs_status_check
    CHECK (status IN ('queued', 'running', 'completed', 'failed'));

-- Live progress. One row per company in the Sheet that is not finished; deleted once it is done.
-- It is stored here, not in memory, so the web app can show what a separate worker is doing.
CREATE TABLE IF NOT EXISTS queue (
    key        text PRIMARY KEY,               -- the domain, or 'name:...' when there is none yet
    name       text NOT NULL,
    run_id     bigint REFERENCES runs(id) ON DELETE SET NULL,
    state      text NOT NULL CHECK (state IN
                 ('queued', 'in_progress', 'pending', 'failed', 'needs_website')),
    step       text,                           -- what the worker is doing right now
    note       text NOT NULL DEFAULT '',       -- the plain reason, when it is not moving
    position   integer NOT NULL DEFAULT 0,     -- order in the Sheet
    started_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now()
);
-- A run that shows no sign of life for a while is treated as crashed.
ALTER TABLE runs ADD COLUMN IF NOT EXISTS heartbeat_at timestamptz;

-- What the worker did for a company, in plain words. One line per topic: "Opening acme.com/about"
-- turns into "Read acme.com/about". Cleared when the company is researched again.
CREATE TABLE IF NOT EXISTS activity (
    id     bigint GENERATED ALWAYS AS IDENTITY,  -- order in which things started
    key    text NOT NULL,                        -- same key as in queue
    topic  text NOT NULL,
    text   text NOT NULL,
    status text NOT NULL CHECK (status IN ('now', 'ok', 'miss')),
    PRIMARY KEY (key, topic)
);
-- The last page the browser had open, one per company.
CREATE TABLE IF NOT EXISTS screenshots (
    key      text PRIMARY KEY,
    url      text NOT NULL,
    image    bytea NOT NULL,
    taken_at timestamptz NOT NULL DEFAULT now()
);
-- Companies added from the public dashboard, to keep a daily limit.
CREATE TABLE IF NOT EXISTS additions (
    id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    added_at timestamptz NOT NULL DEFAULT now()
);
