"use client";

import type { PageProgress } from "@/lib/documents";

import { PageNotes } from "./page-notes";
import { type PageChoice, usePageChoice } from "./use-page-choice";
import { useResults } from "./use-results";

interface Check {
  result: "pass" | "fail" | "not_checked";
  detail: string | null;
}

/** One value as the API sends it. docs/result-format.md explains the parts. */
export interface Value {
  kind: "printed" | "empty" | "calculated";
  value?: string;
  reason?: "not_printed" | "unreadable" | "unclear" | "not_read";
  printed?: string | null;
  status: "confirmed" | "needs_review";
  checks?: Check[];
}

export interface Results {
  complete: boolean;
  invoices: Invoice[];
  next: number | null;
}

type Line = Record<keyof typeof COLUMNS, Value>;
export type Invoice = Record<keyof typeof FIELDS, Value> & {
  line_items: Line[] | Value;
  pages: number[];
  checks: Check[];
};

const FIELDS = {
  invoice_number: "Number",
  invoice_date: "Date",
  supplier: "Supplier",
  customer: "Customer",
  currency: "Currency",
  subtotal: "Subtotal",
  tax: "Tax",
  total: "Total",
};
const COLUMNS = {
  description: "Description",
  quantity: "Quantity",
  unit_price: "Unit price",
  amount: "Amount",
};
const REASONS = {
  not_printed: "Not printed",
  unreadable: "Can’t be read",
  unclear: "Unclear",
  not_read: "Not read",
};

/** What was read from one file so far. `version` changes when there may be more to fetch. */
export function Result({
  documentId,
  pages: progress,
  version,
  reading,
}: {
  documentId: string;
  pages: PageProgress[];
  version: string;
  reading: boolean;
}) {
  const { data, problem, reload } = useResults(documentId, version);
  const pages = usePageChoice(documentId, reload);

  if (problem) return <p role="alert">{problem}</p>;
  if (!data) return <p className="quiet">Loading…</p>;
  const { invoices, complete } = data;
  return (
    <>
      {complete && invoices.length === 0 && <p>No invoices found in this file.</p>}
      {reading && invoices.length > 0 && (
        <p className="quiet">
          The file is still being read, so these results may change.
        </p>
      )}
      {invoices.map((invoice, index) => (
        <section key={index} className="invoice" aria-label={`Invoice ${index + 1}`}>
          {invoices.length > 1 && <h2>Invoice {index + 1}</h2>}
          <Pages
            invoice={invoice}
            before={invoices[index - 1]}
            busy={pages.busy || !complete}
            onChoose={pages.choose}
          />
          {pages.problem && <p role="alert">{pages.problem}</p>}
          {invoice.checks
            .filter((check) => check.result === "fail")
            .map((check) => (
              <p key={check.detail} className="bad">
                {check.detail}
              </p>
            ))}
          <dl>
            {entries(FIELDS).map(([field, name]) => (
              <div key={field}>
                <dt>{name}</dt>
                <dd>
                  <Shown value={invoice[field]} />
                </dd>
              </div>
            ))}
          </dl>
          {Array.isArray(invoice.line_items) ? (
            <Lines lines={invoice.line_items} />
          ) : (
            <p className="quiet">No lines: {empty(invoice.line_items)}</p>
          )}
        </section>
      ))}
      <PageNotes
        pages={progress}
        shown={new Set(invoices.flatMap((invoice) => invoice.pages))}
      />
    </>
  );
}

/** Which pages the invoice is on, and a way to change where it begins. */
function Pages({
  invoice,
  before,
  busy,
  onChoose,
}: {
  invoice: Invoice;
  before: Invoice | undefined;
  busy: boolean;
  onChoose: (page: number, choice: PageChoice) => void;
}) {
  const [first, ...others] = invoice.pages;
  if (first === undefined) return null;
  const follows = before?.pages.at(-1) === first - 1;
  return (
    <p className="pages">
      <span>{others.length > 0 ? `Pages ${invoice.pages.join(", ")}` : `Page ${first}`}</span>
      {follows && (
        <button type="button" disabled={busy} onClick={() => onChoose(first, "join")}>
          Join with page {first - 1}
        </button>
      )}
      {others.map((page) => (
        <button key={page} type="button" disabled={busy} onClick={() => onChoose(page, "split")}>
          Split before page {page}
        </button>
      ))}
    </p>
  );
}

function Lines({ lines }: { lines: Line[] }) {
  return (
    <div className="lines" role="region" aria-label="Lines" tabIndex={0}>
      <table>
        <thead>
          <tr>
            {entries(COLUMNS).map(([field, name]) => (
              <th key={field} scope="col">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {lines.map((line, index) => (
            <tr key={index}>
              {entries(COLUMNS).map(([field]) => (
                <td key={field}>
                  <Shown value={line[field]} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The value, or why there is none. An empty value never looks like a zero. */
function Shown({ value }: { value: Value }) {
  const failed = value.checks?.find((check) => check.result === "fail");
  return (
    <>
      {value.kind === "empty" ? <span className="quiet">{empty(value)}</span> : value.value}
      {value.kind === "calculated" && <small>Worked out, not printed</small>}
      {failed?.detail && <small className="bad">{failed.detail}</small>}
    </>
  );
}

function empty(value: Value): string {
  const reason = REASONS[value.reason ?? "not_read"];
  return value.printed ? `${reason}: ${value.printed}` : reason;
}

function entries<K extends string>(names: Record<K, string>): [K, string][] {
  return Object.entries(names) as [K, string][];
}
