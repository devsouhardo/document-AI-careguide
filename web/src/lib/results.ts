import type { StoredDocument } from "./documents";

export interface Check {
  name?: string;
  result: "pass" | "fail" | "not_checked";
  detail: string | null;
}

export interface Box {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

export type Place =
  | { kind: "page"; page: number; box: Box | null }
  | { kind: "cell"; sheet: string | null; cell: string };

/** One value as the API sends it. docs/result-format.md explains the parts. */
export interface Value {
  kind: "printed" | "empty" | "calculated";
  value?: string;
  reason?: "not_printed" | "unreadable" | "unclear" | "not_read" | null;
  printed?: string | null;
  label?: string | null;
  place?: Place | null;
  status: "confirmed" | "needs_review";
  checks?: Check[];
  /** Set once a person accepted or changed it. */
  decision?: Decision;
}

export interface Decision {
  id: string;
  /** The answer about another invoice that settled this one too. */
  because_of?: string;
  /** The name of the key whose agent had suggested the value. A person accepted it. */
  suggested_by?: string;
}

/** What an agent would put in place of an open value. Its words come from outside. */
export interface Suggestion {
  id: string;
  field: string;
  line: number | null;
  /** Null says that nothing is printed. */
  value: string | null;
  reason: string;
  key_name: string;
}

export type Line = Record<keyof typeof COLUMNS, Value>;
export type Invoice = Record<keyof typeof FIELDS, Value> & {
  id: string;
  /** Sent with every change, so that nobody overwrites what they haven't seen. */
  revision: number;
  line_items: Line[] | Value;
  pages: number[];
  checks: Check[];
  decision?: Decision;
  suggestions?: Suggestion[];
};

/** A correction whose value was gone when the file was read again. */
export interface LostCorrection {
  id: string;
  field: string;
  before: string | null;
  value: string | null;
  page: number | null;
  sheet: string | null;
  cell: string | null;
}

export interface Results {
  status: StoredDocument["status"];
  complete: boolean;
  invoices: Invoice[];
  next: number | null;
  lost_corrections: LostCorrection[];
}

export const FIELDS = {
  invoice_number: "Number",
  invoice_date: "Date",
  supplier: "Supplier",
  customer: "Customer",
  currency: "Currency",
  subtotal: "Subtotal",
  tax: "Tax",
  total: "Total",
};
export const COLUMNS = {
  description: "Description",
  quantity: "Quantity",
  unit_price: "Unit price",
  amount: "Amount",
};
/** What any field is called. */
export const NAMES: Record<string, string> = { ...FIELDS, ...COLUMNS, line_items: "Lines" };
const REASONS = {
  not_printed: "Not printed",
  unreadable: "Can’t be read",
  unclear: "Unclear",
  not_read: "Not read",
};

/** Why there is no value, with the text that couldn't be understood. */
export function empty(value: Pick<Value, "reason" | "printed">): string {
  const reason = REASONS[value.reason ?? "not_read"];
  return value.printed ? `${reason}: ${value.printed}` : reason;
}

/** "1, 2 and 7" */
export function listed(names: (string | number)[]): string {
  if (names.length < 2) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

/** For a supplier that an answer about another invoice settled: that answer, in words. */
export function settledBy(invoices: Invoice[], { decision }: Value): string | null {
  const answer = decision?.because_of;
  if (!answer) return null;
  // It is no longer there when the file was read again and that value is gone.
  const at = invoices.findIndex((one) => one.supplier.decision?.id === answer);
  return `Settled by your answer about ${at < 0 ? "another invoice" : `invoice ${at + 1}`}`;
}

export function entries<K extends string>(names: Record<K, string>): [K, string][] {
  return Object.entries(names) as [K, string][];
}
