-- Finding an invoice by what is on its lines. The names and the number already have such an index.
CREATE INDEX line_items_full_text ON line_items
    USING gin (to_tsvector('simple', left(coalesce(description, ''), 10000)));
