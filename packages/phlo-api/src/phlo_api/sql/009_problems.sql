-- Problems instead of incidents. What was kept with incidents went with them: a problem has
-- who is on it, notes, what was paused for it, its issue, and how it was solved.
DROP TABLE IF EXISTS
    phlo.incident_notification_read, phlo.incident_query_evidence, phlo.incident_effect,
    phlo.incident_schema_decision, phlo.incident_follow_up, phlo.incident_subscription,
    phlo.incident_signal, phlo.incident_event, phlo.asset_incident_policy, phlo.incident;

-- Answers to requests that were sent twice. Problems are only some of those.
ALTER TABLE phlo.incident_command RENAME TO api_command;

-- One time that something was wrong. The same thing wrong again later is another row.
CREATE TABLE phlo.problem (
    problem_id text PRIMARY KEY,
    env text NOT NULL CHECK (env ~ '^[a-z][a-z0-9_-]{0,62}$'),
    kind text NOT NULL CHECK (kind IN ('load', 'check', 'late', 'report')),
    -- What makes it the same thing the next time, such as the reason that loads fail for.
    about text NOT NULL,
    title text NOT NULL,
    says text NOT NULL DEFAULT '',
    -- Every table that it holds up or is about, while it goes on.
    asset_ids jsonb NOT NULL DEFAULT '[]',
    -- What only its kind has, such as the name of a check and how many rows fail it.
    facts jsonb NOT NULL DEFAULT '{}',
    run_id text,
    -- How often it was opened: once, and again each time somebody said that it isn't solved.
    opened integer NOT NULL DEFAULT 1,
    began_at timestamptz NOT NULL,
    last_at timestamptz NOT NULL,
    reporter text,
    taker text,
    taken_at timestamptz,
    ended_at timestamptz,
    -- Who closed it. Nobody when phlo saw that it was over.
    ended_by text,
    solved text,
    issue jsonb,
    -- What an assistant found out about it, and what it offers to do.
    finding jsonb,
    UNIQUE (env, problem_id)
);
CREATE UNIQUE INDEX problem_open ON phlo.problem (env, kind, about) WHERE ended_at IS NULL;
CREATE INDEX problem_same ON phlo.problem (env, kind, about, began_at DESC);
CREATE INDEX problem_tables ON phlo.problem USING gin (asset_ids);

-- When phlo last looked at an environment, so that an older look never undoes a newer one.
CREATE TABLE phlo.problem_look (
    env text PRIMARY KEY,
    observed_at timestamptz NOT NULL
);

CREATE TABLE phlo.problem_note (
    note_id text PRIMARY KEY,
    env text NOT NULL,
    problem_id text NOT NULL,
    author text NOT NULL,
    -- Whether an assistant wrote it, for the person who is its author.
    by_assistant boolean NOT NULL DEFAULT false,
    text text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (env, problem_id) REFERENCES phlo.problem (env, problem_id)
);
CREATE INDEX problem_note_of ON phlo.problem_note (env, problem_id, created_at);

CREATE TABLE phlo.problem_watcher (
    env text NOT NULL,
    problem_id text NOT NULL,
    subject text NOT NULL,
    PRIMARY KEY (env, problem_id, subject),
    FOREIGN KEY (env, problem_id) REFERENCES phlo.problem (env, problem_id)
);

-- What people did about a problem, and when phlo saw that it was over.
CREATE TABLE phlo.problem_event (
    event_id text PRIMARY KEY,
    env text NOT NULL,
    problem_id text NOT NULL,
    -- Nobody when phlo did it.
    actor text,
    kind text NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}',
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (env, event_id),
    FOREIGN KEY (env, problem_id) REFERENCES phlo.problem (env, problem_id)
);
CREATE INDEX problem_event_recent ON phlo.problem_event (env, occurred_at DESC, event_id DESC);

CREATE TABLE phlo.problem_event_read (
    env text NOT NULL,
    subject text NOT NULL,
    event_id text NOT NULL,
    PRIMARY KEY (env, subject, event_id),
    FOREIGN KEY (env, event_id) REFERENCES phlo.problem_event (env, event_id)
);

-- A schedule that somebody wants paused until a problem is over.
CREATE TABLE phlo.problem_pause (
    env text NOT NULL,
    problem_id text NOT NULL,
    schedule_id text NOT NULL,
    asked_by text NOT NULL,
    -- What they are called in the record of who changed what, also when phlo starts it again.
    asked_name text NOT NULL,
    asked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    -- Whether the problem still needs it paused.
    wanted boolean NOT NULL DEFAULT true,
    -- Whether phlo stopped it for this problem, so that phlo starts it again.
    held boolean NOT NULL,
    error text,
    PRIMARY KEY (env, problem_id, schedule_id),
    FOREIGN KEY (env, problem_id) REFERENCES phlo.problem (env, problem_id)
);
CREATE INDEX problem_pause_schedule ON phlo.problem_pause (env, schedule_id);

-- Which side's columns a merge takes, for exactly these two versions of the branches.
CREATE TABLE phlo.merge_decision (
    decision_id text PRIMARY KEY,
    env text NOT NULL CHECK (env ~ '^[a-z][a-z0-9_-]{0,62}$'),
    source_ref text NOT NULL,
    target_ref text NOT NULL,
    source_hash text NOT NULL,
    target_hash text NOT NULL,
    table_key text NOT NULL,
    columns jsonb NOT NULL CHECK (jsonb_typeof(columns) = 'object' AND columns <> '{}'::jsonb),
    actor text NOT NULL,
    justification text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (env, source_ref, target_ref, source_hash, target_hash, table_key)
);
