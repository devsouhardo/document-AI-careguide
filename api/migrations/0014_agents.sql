-- Keys that let a person's agents ask for their files over MCP. docs/mcp.md explains the choices.
CREATE TABLE access_keys (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL CHECK (owner_id <> ''),
    name text NOT NULL CHECK (name <> ''),
    -- SHA-256 of the key. The key itself is shown once and never saved.
    key_hash text NOT NULL UNIQUE CHECK (key_hash ~ '^[0-9a-f]{64}$'),
    access text NOT NULL CHECK (access IN ('read_only', 'full')),
    created_at timestamptz NOT NULL DEFAULT now(),
    last_used_at timestamptz,
    -- The row stays, so that the history still says which key it was.
    cancelled_at timestamptz,
    UNIQUE (id, owner_id)
);
CREATE INDEX access_keys_by_owner ON access_keys (owner_id, created_at);

-- Every call of a tool. It says nothing about what was asked or answered, and names no document,
-- so deleting a document leaves nothing of it here.
CREATE TABLE agent_calls (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id text NOT NULL,
    key_id uuid NOT NULL,
    -- One of our own names, or `unknown`.
    tool text NOT NULL,
    outcome text NOT NULL
        CHECK (outcome IN ('ok', 'not_found', 'wrong_input', 'refused', 'error')),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (key_id, owner_id) REFERENCES access_keys (id, owner_id) ON DELETE CASCADE
);
CREATE INDEX agent_calls_by_owner ON agent_calls (owner_id, id);
CREATE INDEX agent_calls_by_key ON agent_calls (key_id);
