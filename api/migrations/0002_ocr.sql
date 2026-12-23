-- Reading scans: how much of a free allowance is used, and which pages were already read.

-- Shared by everyone, so it has no owner. The place is taken before a request is sent.
CREATE TABLE usage_counts (
    name text NOT NULL,
    period text NOT NULL,
    used integer NOT NULL CHECK (used >= 0),
    PRIMARY KEY (name, period)
);

-- The result itself is in storage, under the document. Deleting the document forgets it.
CREATE TABLE ocr_results (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    document_id uuid NOT NULL,
    content_hash text NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, content_hash),
    FOREIGN KEY (document_id, owner_id) REFERENCES documents (id, owner_id) ON DELETE CASCADE
);
CREATE INDEX ocr_results_by_content ON ocr_results (owner_id, content_hash);

-- How good the picture of a scanned page is, from 0 to 1. Null for digital text.
ALTER TABLE pages ADD COLUMN quality double precision CHECK (quality BETWEEN 0 AND 1);
