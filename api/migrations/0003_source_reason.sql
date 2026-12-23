-- Why a page's own text was used, or why OCR read it instead. Null for pages read before this.
ALTER TABLE pages ADD COLUMN source_reason text;

-- Which reply in ai_calls belongs to this reading of the page. The others are kept as history.
ALTER TABLE pages ADD COLUMN request_hash text CHECK (request_hash ~ '^[0-9a-f]{64}$');
