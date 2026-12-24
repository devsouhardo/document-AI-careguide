import type { Value } from "./results";

interface Shown {
  value: string | null;
  printed: string | null;
  status: Value["status"];
  reason: Value["reason"] | null;
}

/** One invoice as the search shows it. docs/search.md explains the parts. */
export interface Hit {
  invoice_id: string;
  document_id: string;
  filename: string;
  /** False while the file is still being read. */
  complete: boolean;
  status: Value["status"];
  invoice_number: Shown;
  invoice_date: Shown;
  supplier: Shown;
  customer: Shown;
  currency: Shown;
  total: Shown;
  matches: {
    by: "words" | "meaning";
    field: "invoice_number" | "supplier" | "customer" | "description" | "filename" | null;
    line: number | null;
    text: string | null;
    status: Value["status"] | null;
  }[];
  words_missing: string[];
  spot: {
    field: string;
    line: number | null;
    page: number | null;
    sheet: string | null;
    cell: string | null;
  };
}

export interface Found {
  results: Hit[];
  next: number | null;
  /** Words beyond the most that one search looks for. */
  words_skipped: string[];
  meaning: {
    state: "used" | "not_needed" | "unavailable";
    /** Goes after "because". */
    why: string | null;
    not_ready: number;
  };
}

/** Everything a search can have in its address, by the names the API uses. */
export const PARTS = [
  "q",
  "supplier",
  "date_from",
  "date_to",
  "amount_min",
  "amount_max",
  "currency",
  "status",
] as const;

/** The parts that say something, in a fixed order. */
export function queryOf(get: (part: string) => string | null): string {
  const query = new URLSearchParams();
  for (const part of PARTS) {
    const value = get(part)?.trim();
    if (value) query.set(part, value);
  }
  return query.toString();
}

/** The page with the files, which shows the results of this search instead. */
export function addressFor(query: string): string {
  return query ? `/?${query}` : "/";
}

/** The amount with as many zeros at its end as are printed: 327.6 is shown as 327.60. */
export function amountOf({ value, printed }: Pick<Shown, "value" | "printed">): string | null {
  if (value === null || !printed) return value;
  const digits = (text: string) => text.replace(/\D/g, "");
  const missing = digits(printed).length - digits(value).length;
  if (missing <= 0) return value;
  const padded = (value.includes(".") ? value : `${value}.`) + "0".repeat(missing);
  // Only when that is what the digits say. Anything else, such as "0050", stays as it is.
  return digits(padded) === digits(printed) ? padded : value;
}

/** The same parts for the API. They are sent, not put in its address, which every log keeps. */
export function bodyOf(query: string, skip = 0): string {
  return JSON.stringify({ ...Object.fromEntries(new URLSearchParams(query)), skip });
}

/** The file, opened at this invoice with the value marked. `from` is the search to go back to. */
export function addressOf({ document_id: id, invoice_id: invoice, spot }: Hit, from = ""): string {
  const query = new URLSearchParams({ id, invoice, field: spot.field });
  if (spot.line !== null) query.set("line", String(spot.line));
  if (from) query.set("from", from);
  return `/documents?${query}`;
}
