# Database

Postgres with pgvector. The tables are plain SQL files in [`api/migrations/`](../api/migrations/), applied in name order by [`app/db/migrate.py`](../api/app/db/migrate.py).

## Changing the schema

1. Add the next numbered file, such as `0002_add_supplier_index.sql`. Never edit one that is on `main`: the runner refuses a file that changed after it was applied.
2. `make migrate` applies it, then `make db-diagram` redraws the diagram below. A test fails if the diagram is out of date.

Locally, in CI and when deployed, the same command runs. All waiting files are applied in one transaction, so a failure leaves the database as it was. That also means a migration can't use `CREATE INDEX CONCURRENTLY`.

Tests use their own databases, named `careguide_test_...`, which are rebuilt on every run. Your local data is never touched.

## Tables

| Table | Holds |
| --- | --- |
| `documents` | One uploaded file and how far it has got |
| `pages` | The full text of each page |
| `invoices`, `line_items` | The values, typed, for searching and comparing |
| `page_outcomes` | How each page ended, also one that couldn't be read |
| `evidence` | One row for each value: its printed text and place, or why it is empty |
| `check_results` | The checks on each value |
| `corrections` | What a person accepted or changed, and the spot it belongs to |
| `jobs` | Background work, one row for each page |
| `processing_history` | What happened to a file, in order |
| `comparisons` | Two documents [compared](comparisons.md), and what they looked like then |
| `match_decisions` | What a person said about whether two compared invoices are the same one |
| `ai_calls` | Every AI request, and the replies that can be reused |
| `sheets` | What became of each sheet of a spreadsheet, and the rows that weren't used |
| `ocr_results` | Which pictures were already read, and by which document |
| `access_keys` | The hash of each key that a person made for an [agent](mcp.md) |
| `agent_calls` | Which tool an agent called and how that ended. It names no document |
| `suggestions` | What an agent would put in place of an open value, and why. It changes nothing until a person [accepts it](corrections.md#suggestions-of-agents) |
| `usage_counts` | How much of each free allowance is used. Shared by everyone, so it has no owner |
| `deletions` | The IDs of deleted files whose folder in storage may not be empty yet. No owner, and nothing about the file |
| `ai_limits` | What each AI model may still be asked, and until when it is paused. No owner either |

## Rules

- **Every row has an owner**, except in `usage_counts`, `ai_limits` and `deletions`. Foreign keys include `owner_id`, so the database refuses a row whose parent belongs to someone else.
- **Money is `exact_decimal`**: `numeric` without `NaN` or infinity. It keeps every digit, including trailing zeros. The only floating-point columns are positions and page sizes.
- **An empty value is `NULL`** in `invoices` or `line_items`, and its `evidence` row says why. It is never `0`.
- **Files, page images and word positions stay in storage.** The free database holds 1 GB; page text and results are all it keeps.
- **Deleting a document deletes everything about it.** Only [`deletion.py`](../api/app/documents/deletion.py) does that, because its [folder in storage](security.md#deleting) has to go too. Deleting only its invoices, as reprocessing does, keeps the corrections.

The [result format](result-format.md) explains `kind`, `reason`, `status` and the checks.

## Diagram

```mermaid
erDiagram
    access_keys ||--o{ agent_calls : key_id
    access_keys |o--o{ corrections : suggested_by
    access_keys ||--o{ suggestions : key_id
    comparisons ||--o{ match_decisions : comparison_id
    corrections |o--o{ corrections : because_of
    corrections |o--o{ evidence : correction_id
    corrections |o--o{ invoices : correction_id
    documents ||--o{ ai_calls : document_id
    documents ||--o{ comparisons : left_document_id
    documents ||--o{ comparisons : right_document_id
    documents ||--o{ corrections : document_id
    documents ||--o{ earlier_results : document_id
    documents ||--o{ invoices : document_id
    documents ||--o{ jobs : document_id
    documents ||--o{ ocr_results : document_id
    documents ||--o{ page_choices : document_id
    documents ||--o{ page_outcomes : document_id
    documents ||--o{ pages : document_id
    documents ||--o{ processing_history : document_id
    documents ||--o{ sheets : document_id
    evidence ||--o{ check_results : evidence_id
    invoices |o--o{ corrections : invoice_id
    invoices ||--o{ evidence : invoice_id
    invoices ||--o{ invoice_checks : invoice_id
    invoices ||--o{ line_items : invoice_id
    invoices ||--o{ suggestions : invoice_id
    line_items |o--o{ evidence : line_item_id
    access_keys {
        uuid id
        text owner_id
        text name
        text key_hash
        text access
        timestamp_with_time_zone created_at
        timestamp_with_time_zone last_used_at
        timestamp_with_time_zone cancelled_at
    }
    agent_calls {
        bigint id
        text owner_id
        uuid key_id
        text tool
        text outcome
        timestamp_with_time_zone created_at
    }
    ai_calls {
        uuid id
        text owner_id
        uuid document_id
        integer page_number
        text model
        text prompt_version
        text request_hash
        text outcome
        text reply
        integer input_tokens
        integer output_tokens
        integer duration_ms
        timestamp_with_time_zone created_at
        timestamp_with_time_zone replaced_at
    }
    ai_limits {
        text model
        timestamp_with_time_zone[] recent
        timestamp_with_time_zone paused_until
        text paused_why
        integer refusals
    }
    check_results {
        uuid id
        text owner_id
        uuid evidence_id
        integer position
        text name
        text result
        boolean confirms
        text detail
    }
    comparisons {
        uuid id
        text owner_id
        uuid left_document_id
        uuid right_document_id
        jsonb result
        timestamp_with_time_zone created_at
        jsonb decided
    }
    corrections {
        uuid id
        text owner_id
        uuid document_id
        uuid invoice_id
        integer line_position
        text field
        text old_value
        text new_value
        integer page_number
        double_precision box_left
        double_precision box_top
        double_precision box_right
        double_precision box_bottom
        text sheet
        text cell
        text created_by
        timestamp_with_time_zone created_at
        text place_field
        boolean placed
        timestamp_with_time_zone dismissed_at
        uuid because_of
        uuid suggested_by
    }
    deletions {
        uuid document_id
        timestamp_with_time_zone deleted_at
        timestamp_with_time_zone erased_at
    }
    documents {
        uuid id
        text owner_id
        text filename
        text content_type
        bigint size_bytes
        text sha256
        text storage_key
        text status
        integer page_count
        text error
        timestamp_with_time_zone created_at
        timestamp_with_time_zone finished_at
        timestamp_with_time_zone paused_until
        text paused_why
        timestamp_with_time_zone fresh_since
    }
    earlier_results {
        uuid id
        text owner_id
        uuid document_id
        jsonb result
        text error
        timestamp_with_time_zone created_at
    }
    evidence {
        uuid id
        text owner_id
        uuid invoice_id
        uuid line_item_id
        text field
        text kind
        text status
        text reason
        text printed
        text label
        integer page_number
        double_precision box_left
        double_precision box_top
        double_precision box_right
        double_precision box_bottom
        text sheet
        text cell
        uuid correction_id
    }
    invoice_checks {
        uuid id
        text owner_id
        uuid invoice_id
        integer position
        text name
        text result
        boolean confirms
        text detail
    }
    invoices {
        uuid id
        text owner_id
        uuid document_id
        integer position
        integer schema_version
        text invoice_number
        date invoice_date
        text supplier
        text customer
        text currency
        exact_decimal subtotal
        exact_decimal tax
        exact_decimal total
        vector_768 embedding
        timestamp_with_time_zone created_at
        integer[] pages
        integer revision
        jsonb extras
        uuid correction_id
    }
    jobs {
        uuid id
        text owner_id
        uuid document_id
        integer page_number
        text kind
        text status
        integer attempts
        timestamp_with_time_zone run_after
        uuid claim_id
        timestamp_with_time_zone claimed_until
        text error
        timestamp_with_time_zone created_at
        timestamp_with_time_zone finished_at
        boolean alone
    }
    line_items {
        uuid id
        text owner_id
        uuid invoice_id
        integer position
        text description
        exact_decimal quantity
        exact_decimal unit_price
        exact_decimal amount
    }
    match_decisions {
        uuid id
        text owner_id
        uuid comparison_id
        integer left_position
        integer right_position
        boolean same
        text created_by
        timestamp_with_time_zone created_at
        timestamp_with_time_zone undone_at
    }
    ocr_results {
        uuid id
        text owner_id
        uuid document_id
        text content_hash
        timestamp_with_time_zone created_at
    }
    page_choices {
        uuid id
        text owner_id
        uuid document_id
        integer page_number
        text choice
        timestamp_with_time_zone created_at
    }
    page_outcomes {
        uuid id
        text owner_id
        uuid document_id
        integer page_number
        text outcome
        text detail
    }
    pages {
        uuid id
        text owner_id
        uuid document_id
        integer page_number
        text text
        text text_source
        double_precision width
        double_precision height
        timestamp_with_time_zone created_at
        double_precision quality
        text source_reason
        text request_hash
        text[] reread_hashes
    }
    processing_history {
        bigint id
        text owner_id
        uuid document_id
        integer page_number
        text event
        text detail
        timestamp_with_time_zone created_at
    }
    sheets {
        uuid id
        text owner_id
        uuid document_id
        integer position
        text name
        text state
        text why
        integer rows_used
        jsonb rows_skipped
    }
    suggestions {
        uuid id
        text owner_id
        uuid invoice_id
        integer line_position
        text field
        text seen_value
        text value
        text reason
        uuid key_id
        timestamp_with_time_zone created_at
        timestamp_with_time_zone dismissed_at
    }
    usage_counts {
        text name
        text period
        integer used
    }
```
