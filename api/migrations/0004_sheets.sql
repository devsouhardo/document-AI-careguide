-- What became of each sheet of a spreadsheet, so that nothing is left out silently.
CREATE TABLE sheets (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    document_id uuid NOT NULL,
    position integer NOT NULL CHECK (position >= 1),
    -- Null for a CSV file, which has no sheets.
    name text,
    state text NOT NULL CHECK (state IN ('used', 'hidden', 'skipped')),
    why text,
    rows_used integer NOT NULL CHECK (rows_used >= 0),
    -- A list of {"row": 7, "why": "The row is hidden"}
    rows_skipped jsonb NOT NULL,
    UNIQUE (document_id, position),
    FOREIGN KEY (document_id, owner_id) REFERENCES documents (id, owner_id) ON DELETE CASCADE,
    CHECK (state = 'used' OR why IS NOT NULL)
);
