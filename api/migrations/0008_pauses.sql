-- Google's limits for each AI model. One row for each, shared by every worker.
CREATE TABLE ai_limits (
    model text PRIMARY KEY,
    -- When the latest requests were sent, to count those of the last minute.
    recent timestamptz[] NOT NULL DEFAULT '{}',
    paused_until timestamptz,
    paused_why text,
    -- How often in a row Google said that a limit is reached.
    refusals integer NOT NULL DEFAULT 0 CHECK (refusals >= 0)
);

-- Set while a file waits for a limit to reset. Its tasks are still waiting, so it isn't a failure.
ALTER TABLE documents
    ADD COLUMN paused_until timestamptz,
    ADD COLUMN paused_why text,
    ADD CHECK (num_nonnulls(paused_until, paused_why) IN (0, 2));
