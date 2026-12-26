-- Up to which failure each person has read about a reason that loads fail for.
CREATE TABLE IF NOT EXISTS phlo.failed_load_read (
    env text NOT NULL,
    subject text NOT NULL,
    reason_id text NOT NULL,
    read_until timestamptz NOT NULL,
    PRIMARY KEY (env, subject, reason_id)
);
