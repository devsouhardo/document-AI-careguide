-- Files, page text, results, checks and history. docs/database.md explains the choices.
CREATE EXTENSION IF NOT EXISTS vector;

-- Exact, any size, and never NaN or infinity, which numeric alone would accept.
CREATE DOMAIN exact_decimal AS numeric
    CHECK (VALUE NOT IN ('NaN', 'Infinity', '-Infinity'));

CREATE TABLE documents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL CHECK (owner_id <> ''),
    filename text NOT NULL,
    content_type text NOT NULL,
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    sha256 text CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    storage_key text NOT NULL UNIQUE,
    status text NOT NULL DEFAULT 'uploading'
        CHECK (status IN ('uploading', 'processing', 'done', 'failed')),
    page_count integer CHECK (page_count >= 0),
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    UNIQUE (id, owner_id)
);
CREATE INDEX documents_by_owner ON documents (owner_id, created_at DESC);
CREATE INDEX documents_by_content ON documents (owner_id, sha256);

-- Every child points at (id, owner_id), so a row can't belong to someone else's document.
CREATE TABLE pages (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    document_id uuid NOT NULL,
    page_number integer NOT NULL CHECK (page_number >= 1),
    text text NOT NULL,
    text_source text NOT NULL CHECK (text_source IN ('digital', 'ocr')),
    width double precision NOT NULL CHECK (width > 0),
    height double precision NOT NULL CHECK (height > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, page_number),
    FOREIGN KEY (document_id, owner_id) REFERENCES documents (id, owner_id) ON DELETE CASCADE
);
-- 'simple' keeps names and numbers as written, in any language. A tsvector can't pass 1 MB.
CREATE INDEX pages_full_text ON pages USING gin (to_tsvector('simple', left(text, 200000)));

CREATE TABLE invoices (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    document_id uuid NOT NULL,
    position integer NOT NULL CHECK (position >= 1),
    schema_version integer NOT NULL,
    invoice_number text,
    invoice_date date,
    supplier text,
    customer text,
    currency text CHECK (currency ~ '^[A-Z]{3}$'),
    subtotal exact_decimal,
    tax exact_decimal,
    total exact_decimal,
    embedding vector(768),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, owner_id),
    UNIQUE (document_id, position),
    FOREIGN KEY (document_id, owner_id) REFERENCES documents (id, owner_id) ON DELETE CASCADE
);
CREATE INDEX invoices_by_number ON invoices (owner_id, invoice_number);
CREATE INDEX invoices_full_text ON invoices USING gin (to_tsvector('simple',
    coalesce(invoice_number, '') || ' ' || coalesce(supplier, '') || ' ' || coalesce(customer, '')));
CREATE INDEX invoices_embedding ON invoices USING hnsw (embedding vector_cosine_ops);

CREATE TABLE line_items (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    invoice_id uuid NOT NULL,
    position integer NOT NULL CHECK (position >= 1),
    description text,
    quantity exact_decimal,
    unit_price exact_decimal,
    amount exact_decimal,
    UNIQUE (id, invoice_id),
    UNIQUE (invoice_id, position),
    FOREIGN KEY (invoice_id, owner_id) REFERENCES invoices (id, owner_id) ON DELETE CASCADE
);

-- One row for each value in the result format: how it was read, where, or why it is empty.
CREATE TABLE evidence (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    invoice_id uuid NOT NULL,
    line_item_id uuid,
    field text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('printed', 'empty', 'calculated')),
    status text NOT NULL CHECK (status IN ('confirmed', 'needs_review')),
    reason text CHECK (reason IN ('not_printed', 'unreadable', 'unclear', 'not_read')),
    printed text,
    label text,
    page_number integer CHECK (page_number >= 1),
    box_left double precision,
    box_top double precision,
    box_right double precision,
    box_bottom double precision,
    sheet text,
    cell text,
    UNIQUE (id, owner_id),
    UNIQUE NULLS NOT DISTINCT (invoice_id, line_item_id, field),
    FOREIGN KEY (invoice_id, owner_id) REFERENCES invoices (id, owner_id) ON DELETE CASCADE,
    FOREIGN KEY (line_item_id, invoice_id) REFERENCES line_items (id, invoice_id) ON DELETE CASCADE,
    CHECK ((kind = 'printed') = (reason IS NULL)),
    CHECK (kind <> 'printed' OR (printed IS NOT NULL AND num_nonnulls(page_number, cell) = 1)),
    CHECK (kind <> 'calculated'
        OR (status = 'needs_review' AND num_nonnulls(printed, label, page_number, cell) = 0)),
    CHECK (num_nonnulls(page_number, cell) <= 1),
    CHECK (num_nonnulls(box_left, box_top, box_right, box_bottom) IN (0, 4)),
    CHECK (box_left IS NULL OR page_number IS NOT NULL),
    CHECK (sheet IS NULL OR cell IS NOT NULL)
);
CREATE INDEX evidence_to_review ON evidence (owner_id, invoice_id) WHERE status = 'needs_review';
CREATE INDEX evidence_by_line_item ON evidence (line_item_id);

CREATE TABLE check_results (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    evidence_id uuid NOT NULL,
    position integer NOT NULL CHECK (position >= 1),
    name text NOT NULL,
    result text NOT NULL CHECK (result IN ('pass', 'fail', 'not_checked')),
    confirms boolean NOT NULL,
    detail text,
    UNIQUE (evidence_id, position),
    FOREIGN KEY (evidence_id, owner_id) REFERENCES evidence (id, owner_id) ON DELETE CASCADE,
    CHECK (result = 'pass' OR detail IS NOT NULL)
);

-- Tied to the file and the spot on it. Reprocessing replaces invoices, and must not lose these.
CREATE TABLE corrections (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    document_id uuid NOT NULL,
    invoice_id uuid,
    line_position integer CHECK (line_position >= 1),
    field text NOT NULL,
    old_value text,
    new_value text,
    page_number integer CHECK (page_number >= 1),
    box_left double precision,
    box_top double precision,
    box_right double precision,
    box_bottom double precision,
    sheet text,
    cell text,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (document_id, owner_id) REFERENCES documents (id, owner_id) ON DELETE CASCADE,
    FOREIGN KEY (invoice_id, owner_id) REFERENCES invoices (id, owner_id)
        ON DELETE SET NULL (invoice_id)
);
CREATE INDEX corrections_by_document ON corrections (document_id, created_at);
CREATE INDEX corrections_by_invoice ON corrections (invoice_id);

-- One row for each piece of work. page_number is null for work on the whole file.
CREATE TABLE jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    document_id uuid NOT NULL,
    page_number integer CHECK (page_number >= 1),
    kind text NOT NULL,
    status text NOT NULL DEFAULT 'waiting'
        CHECK (status IN ('waiting', 'running', 'done', 'failed')),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    run_after timestamptz NOT NULL DEFAULT now(),
    claim_id uuid,
    claimed_until timestamptz,
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    UNIQUE NULLS NOT DISTINCT (document_id, kind, page_number),
    FOREIGN KEY (document_id, owner_id) REFERENCES documents (id, owner_id) ON DELETE CASCADE,
    CHECK ((status = 'running') = (claim_id IS NOT NULL)),
    CHECK ((claim_id IS NULL) = (claimed_until IS NULL))
);
CREATE INDEX jobs_to_do ON jobs (run_after) WHERE status IN ('waiting', 'running');

CREATE TABLE processing_history (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id text NOT NULL,
    document_id uuid NOT NULL,
    page_number integer CHECK (page_number >= 1),
    event text NOT NULL,
    detail text,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (document_id, owner_id) REFERENCES documents (id, owner_id) ON DELETE CASCADE
);
CREATE INDEX processing_history_by_document ON processing_history (document_id, id);

CREATE TABLE comparisons (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    left_document_id uuid NOT NULL,
    right_document_id uuid NOT NULL,
    result jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (left_document_id, owner_id) REFERENCES documents (id, owner_id) ON DELETE CASCADE,
    FOREIGN KEY (right_document_id, owner_id) REFERENCES documents (id, owner_id) ON DELETE CASCADE,
    CHECK (left_document_id <> right_document_id)
);
CREATE INDEX comparisons_by_owner ON comparisons (owner_id, created_at DESC);
CREATE INDEX comparisons_by_left ON comparisons (left_document_id);
CREATE INDEX comparisons_by_right ON comparisons (right_document_id);

-- Every request to an AI. A usable reply is found again by its request_hash instead of asked for twice.
CREATE TABLE ai_calls (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL,
    document_id uuid NOT NULL,
    page_number integer CHECK (page_number >= 1),
    model text NOT NULL,
    prompt_version text NOT NULL,
    request_hash text NOT NULL CHECK (request_hash ~ '^[0-9a-f]{64}$'),
    outcome text NOT NULL CHECK (outcome IN ('ok', 'cut_off', 'invalid', 'error')),
    reply text,
    input_tokens integer,
    output_tokens integer,
    duration_ms integer,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (document_id, owner_id) REFERENCES documents (id, owner_id) ON DELETE CASCADE,
    CHECK (outcome <> 'ok' OR reply IS NOT NULL)
);
CREATE UNIQUE INDEX ai_calls_reusable ON ai_calls (document_id, page_number, request_hash)
    NULLS NOT DISTINCT WHERE outcome = 'ok';
CREATE INDEX ai_calls_by_model ON ai_calls (model, created_at);
