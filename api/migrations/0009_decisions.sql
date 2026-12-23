-- What a person decided about a value, tied to the value and to the spot it was read from.
ALTER TABLE corrections
    -- The field whose position is saved here. It is another one when the value itself has none.
    ADD COLUMN place_field text,
    -- False when the file was read again and the value it belongs to is no longer there.
    ADD COLUMN placed boolean NOT NULL DEFAULT true,
    ADD COLUMN dismissed_at timestamptz,
    ADD UNIQUE (id, owner_id);

ALTER TABLE evidence
    ADD COLUMN correction_id uuid,
    ADD FOREIGN KEY (correction_id, owner_id) REFERENCES corrections (id, owner_id),
    DROP CONSTRAINT evidence_check1,
    -- A value that a person added was never read, so it has no place.
    ADD CONSTRAINT evidence_printed_has_place CHECK (kind <> 'printed' OR (printed IS NOT NULL
        AND (num_nonnulls(page_number, cell) = 1 OR correction_id IS NOT NULL)));
CREATE INDEX evidence_by_correction ON evidence (correction_id);

ALTER TABLE invoices
    -- Goes up with every change, so that two people can't overwrite each other unseen.
    ADD COLUMN revision integer NOT NULL DEFAULT 1,
    -- A list of {"kind": "discount", "value": "5.00"}
    ADD COLUMN extras jsonb NOT NULL DEFAULT '[]',
    -- Set when a person looked at the doubts about the invoice as a whole.
    ADD COLUMN correction_id uuid,
    ADD FOREIGN KEY (correction_id, owner_id) REFERENCES corrections (id, owner_id);
CREATE INDEX invoices_by_correction ON invoices (correction_id);
