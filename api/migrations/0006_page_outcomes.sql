-- How each page of a file ended. Written with the result, one row for every page, also for one
-- that couldn't be read and so has no row in pages.
CREATE TABLE page_outcomes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    document_id uuid NOT NULL,
    page_number integer NOT NULL CHECK (page_number >= 1),
    outcome text NOT NULL CHECK (outcome IN ('used', 'irrelevant', 'flagged', 'failed')),
    detail text,
    UNIQUE (document_id, page_number),
    FOREIGN KEY (document_id, owner_id) REFERENCES documents (id, owner_id) ON DELETE CASCADE,
    CHECK (outcome = 'used' OR detail IS NOT NULL)
);
