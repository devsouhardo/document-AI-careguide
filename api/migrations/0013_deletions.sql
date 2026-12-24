-- Files that were deleted and whose objects in storage may not all be gone yet. It is written in the
-- same transaction that deletes the document, so a stop in between never leaves a file that nobody
-- can find. It holds nothing about the file but its ID, and the row goes too after a day.
CREATE TABLE deletions (
    document_id uuid PRIMARY KEY,
    deleted_at timestamptz NOT NULL DEFAULT now(),
    -- When its folder in storage was last emptied. Null while that still has to happen.
    erased_at timestamptz
);
