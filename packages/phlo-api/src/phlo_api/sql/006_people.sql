-- What the people who did something are called, so that pages can name them and not their ids.
CREATE TABLE IF NOT EXISTS phlo.person (
    subject text PRIMARY KEY,
    name text NOT NULL
);
