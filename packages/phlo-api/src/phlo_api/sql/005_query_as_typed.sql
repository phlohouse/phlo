-- The words someone typed, for their own list of what they asked. The statement beside it is
-- the checked one, without layout and comments. A row from before this has none.
ALTER TABLE phlo.query_execution ADD COLUMN IF NOT EXISTS typed text;
