-- What a person said about whether two invoices of a comparison are the same one.
ALTER TABLE comparisons
    ADD UNIQUE (id, owner_id),
    -- The answer with every decision below in it. Null without one. `result` never changes.
    ADD COLUMN decided jsonb;

CREATE TABLE match_decisions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    comparison_id uuid NOT NULL,
    -- From 1, in the order of each file's results as they were when compared.
    left_position integer NOT NULL CHECK (left_position >= 1),
    right_position integer NOT NULL CHECK (right_position >= 1),
    same boolean NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    -- Set when the person takes it back. The row stays as history.
    undone_at timestamptz,
    FOREIGN KEY (comparison_id, owner_id) REFERENCES comparisons (id, owner_id) ON DELETE CASCADE
);
-- One answer for each pair, and no invoice can be the same as two others.
CREATE UNIQUE INDEX match_decisions_one_answer
    ON match_decisions (comparison_id, left_position, right_position) WHERE undone_at IS NULL;
CREATE UNIQUE INDEX match_decisions_one_right
    ON match_decisions (comparison_id, left_position) WHERE same AND undone_at IS NULL;
CREATE UNIQUE INDEX match_decisions_one_left
    ON match_decisions (comparison_id, right_position) WHERE same AND undone_at IS NULL;
