-- The pages an invoice was read from, in order. Empty for a spreadsheet.
ALTER TABLE invoices ADD COLUMN pages integer[] NOT NULL DEFAULT '{}';

-- Checks of an invoice as a whole, beside those of its single values in check_results.
CREATE TABLE invoice_checks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    invoice_id uuid NOT NULL,
    position integer NOT NULL CHECK (position >= 1),
    name text NOT NULL,
    result text NOT NULL CHECK (result IN ('pass', 'fail', 'not_checked')),
    confirms boolean NOT NULL,
    detail text,
    UNIQUE (invoice_id, position),
    FOREIGN KEY (invoice_id, owner_id) REFERENCES invoices (id, owner_id) ON DELETE CASCADE,
    CHECK (result = 'pass' OR detail IS NOT NULL)
);

-- What a person decided about the place where a page begins. Kept when the file is read again.
CREATE TABLE page_choices (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    document_id uuid NOT NULL,
    page_number integer NOT NULL CHECK (page_number >= 2),
    choice text NOT NULL CHECK (choice IN ('join', 'split')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, page_number),
    FOREIGN KEY (document_id, owner_id) REFERENCES documents (id, owner_id) ON DELETE CASCADE
);
