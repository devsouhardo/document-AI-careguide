-- Reading a file again keeps what is there until something better has arrived.

ALTER TABLE documents
    -- Set when a person asks for a fresh reading. Replies and scans from before it aren't used again.
    ADD COLUMN fresh_since timestamptz;

-- A fresh reply to the same request takes the place of the earlier one, which stays as history.
ALTER TABLE ai_calls ADD COLUMN replaced_at timestamptz;
DROP INDEX ai_calls_reusable;
CREATE UNIQUE INDEX ai_calls_reusable ON ai_calls (document_id, page_number, request_hash)
    NULLS NOT DISTINCT WHERE outcome = 'ok' AND replaced_at IS NULL;

-- The whole result as it was just before each time a file was read again.
CREATE TABLE earlier_results (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    document_id uuid NOT NULL,
    result jsonb NOT NULL,
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (document_id, owner_id) REFERENCES documents (id, owner_id) ON DELETE CASCADE
);
CREATE INDEX earlier_results_by_document ON earlier_results (document_id, created_at);
