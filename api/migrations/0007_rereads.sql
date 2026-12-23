-- Further readings of a page by other models, in order. They are in ai_calls, as the first one is.
ALTER TABLE pages ADD COLUMN reread_hashes text[] NOT NULL DEFAULT '{}';
