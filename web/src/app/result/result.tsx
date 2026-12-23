"use client";

import { useEffect, useState } from "react";

import { ApiError, useApi } from "@/lib/api";

/** One value as the API sends it. docs/result-format.md explains the parts. */
export interface Value {
  kind: "printed" | "empty" | "calculated";
  value?: string;
  reason?: "not_printed" | "unreadable" | "unclear" | "not_read";
  printed?: string | null;
  status: "confirmed" | "needs_review";
  checks?: { result: "pass" | "fail" | "not_checked"; detail: string | null }[];
}

type Line = Record<keyof typeof COLUMNS, Value>;
export type Invoice = Record<keyof typeof FIELDS, Value> & { line_items: Line[] | Value };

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

/** What was read from one file, fetched when it is first shown. */
export function Result({ documentId }: { documentId: string }) {
  const api = useApi();
  const [invoices, setInvoices] = useState<Invoice[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    const control = new AbortController();
    api<{ invoices: Invoice[] }>(`/documents/${documentId}/result`, { signal: control.signal })
      .then((result) => setInvoices(result.invoices))
      .catch((error: unknown) => {
        if (control.signal.aborted) return;
        setProblem(error instanceof ApiError ? error.message : "Something went wrong. Try again");
      });
    return () => control.abort();
  }, [api, documentId]);

  if (problem) return <p role="alert">{problem}</p>;
  if (!invoices) return <p className="quiet">Loading…</p>;
  if (invoices.length === 0) return <p>No invoices found in this file.</p>;
  return invoices.map((invoice, index) => (
    <section key={index} className="invoice" aria-label={`Invoice ${index + 1}`}>
      {invoices.length > 1 && <h2>Invoice {index + 1}</h2>}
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
  ));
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
