-- One answer can settle the same supplier on several invoices of a file.
ALTER TABLE corrections
    -- The answer that settled this value as well. Null when a person decided about the value itself.
    ADD COLUMN because_of uuid,
    ADD FOREIGN KEY (because_of, owner_id) REFERENCES corrections (id, owner_id);
CREATE INDEX corrections_by_answer ON corrections (because_of);
