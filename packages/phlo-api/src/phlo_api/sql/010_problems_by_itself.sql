-- What phlo did about a problem without anyone asking, so that it does each thing once, also
-- when several processes of the API look at the same time.
CREATE TABLE phlo.problem_by_itself (
    env text NOT NULL,
    problem_id text NOT NULL,
    what text NOT NULL CHECK (what IN ('look-into', 'make-issues', 'close-issues')),
    state text NOT NULL CHECK (state IN ('working', 'done', 'failed')),
    tries integer NOT NULL DEFAULT 1,
    at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (env, problem_id, what),
    FOREIGN KEY (env, problem_id) REFERENCES phlo.problem (env, problem_id)
);
CREATE INDEX problem_by_itself_recent ON phlo.problem_by_itself (what, at);

-- Since when phlo does each of these. Problems from before that are left to people.
CREATE TABLE phlo.problem_by_itself_since (
    env text NOT NULL,
    what text NOT NULL,
    since timestamptz NOT NULL,
    PRIMARY KEY (env, what)
);

-- What pages call Flo where it did something that nobody asked for.
INSERT INTO phlo.person (subject, name) VALUES ('phlo:flo', 'Flo') ON CONFLICT DO NOTHING;
