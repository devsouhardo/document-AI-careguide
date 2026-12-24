-- What a person's agents suggest about values. Only a person can turn one into a correction.
CREATE TABLE suggestions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    -- Reading a file again or joining its pages in another way replaces its invoices. Their
    -- suggestions go with them, so none can end up on another value.
    invoice_id uuid NOT NULL,
    -- Null for a value of the invoice itself.
    line_position integer CHECK (line_position >= 1),
    field text NOT NULL,
    -- What was there when it was suggested, and what should be there. Null when empty.
    seen_value text,
    value text,
    reason text NOT NULL CHECK (reason <> ''),
    key_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    -- Set when a person doesn't want it. The row stays, so that it isn't suggested again.
    dismissed_at timestamptz,
    FOREIGN KEY (invoice_id, owner_id) REFERENCES invoices (id, owner_id) ON DELETE CASCADE,
    FOREIGN KEY (key_id, owner_id) REFERENCES access_keys (id, owner_id) ON DELETE CASCADE
);
CREATE INDEX suggestions_by_invoice ON suggestions (invoice_id);
CREATE INDEX suggestions_by_key ON suggestions (key_id);

ALTER TABLE corrections
    -- The key whose suggestion the person accepted. `created_by` is always the person.
    ADD COLUMN suggested_by uuid,
    ADD FOREIGN KEY (suggested_by, owner_id) REFERENCES access_keys (id, owner_id);
