import { COLUMNS, entries, NAMES, type Place, type Value } from "./results";

/** Two files compared, as the API sends it. docs/comparisons.md explains the parts. */
export interface Comparison {
  id: string;
  current: boolean;
  outdated: string | null;
  left: ComparedFile;
  right: ComparedFile;
  counts: { left: number; right: number; compared: number };
  invoices: ComparedInvoice[];
  decisions: Decision[];
}

export type Side = "left" | "right";
export const SIDES = [
  ["left", "Left"],
  ["right", "Right"],
] as const;

export interface ComparedFile {
  document_id: string;
  filename: string;
  unread: string[];
}

/** What a person said about two invoices, by their positions. */
export interface Decision {
  left: number;
  right: number;
  same: boolean;
}

export type Seen = Pick<Value, "kind" | "printed" | "reason" | "status"> & {
  value: string | null;
  place: Place | null;
};

export interface Finding {
  field: string;
  left: Seen | null;
  right: Seen | null;
  why: string | null;
}

const IDENTITY = ["invoice_number", "invoice_date", "supplier", "total"] as const;
export type InvoiceSeen = Record<(typeof IDENTITY)[number], Seen> & { position: number };
type LineSeen = Record<keyof typeof COLUMNS, Seen> & { line: number };
type Status = "different" | "missing_left" | "missing_right" | "unsure";

export interface ComparedLine {
  status: Status;
  left: LineSeen | null;
  right: LineSeen | null;
  differences: Finding[];
  doubts: Finding[];
  reasons: string[];
}

export interface ComparedInvoice {
  status: Status | "matched";
  left: InvoiceSeen | null;
  right: InvoiceSeen | null;
  differences: Finding[];
  doubts: Finding[];
  reasons: string[];
  /** Worth knowing, but no doubt. */
  notes: string[];
  not_compared: string[];
  candidates: number[];
  lines_compared: number;
  lines: ComparedLine[];
}

/** One value on both sides, as a row of a table. */
export interface Row extends Finding {
  key: string;
  name: string;
  differs: boolean;
}

/** Why an unsure one is unsure. What may be a real problem comes first. */
export const DOUBTS = {
  differs: "A value looks different, but isn’t confirmed",
  several: "Several invoices fit equally well",
  alone: "Found in one file, but it may also be in the other",
  unconfirmed: "Nothing looks different, but not everything is confirmed",
};

export function doubtOf(one: ComparedInvoice): keyof typeof DOUBTS {
  if (one.candidates.length > 0) return "several";
  if (!one.left || !one.right) return "alone";
  return differencesOf(one).length > 0 ? "differs" : "unconfirmed";
}

/** Whether nothing at all is left to wonder about. Only then may the page say so. */
export function allMatch({ current, invoices, left, right }: Comparison): boolean {
  return (
    current &&
    invoices.length > 0 &&
    left.unread.length + right.unread.length === 0 &&
    invoices.every((one) => one.status === "matched" && one.not_compared.length === 0)
  );
}

/** What was left out, because one of the files has no column for it. */
export function notCompared(invoices: ComparedInvoice[]): string[] {
  return [...new Set(invoices.flatMap((one) => one.not_compared))].map((one) => NAMES[one] ?? one);
}

/** The rows to show at once, and those that can wait until somebody asks. */
export function rowsOf(one: ComparedInvoice): { shown: Row[]; folded: Row[] } {
  const differences = differencesOf(one);
  const doubts = [
    ...one.doubts.map((finding) => row(finding, false)),
    ...one.lines.flatMap((line) => [
      ...line.doubts.map((finding) => row(finding, false, line)),
      // A line that is a question as a whole has no value to point at.
      ...(line.reasons.length > 0 && line.differences.length === 0
        ? [asWhole(line)]
        : []),
    ]),
  ];
  const identity = IDENTITY.map(
    (field) =>
      doubts.find((doubt) => doubt.key === `/${field}`) ??
      row(
        { field, left: one.left?.[field] ?? null, right: one.right?.[field] ?? null, why: null },
        false,
      ),
  ).filter((each) => !differences.some((other) => other.key === each.key));
  const besides = doubts.filter((doubt) => !identity.includes(doubt));

  if (one.status === "different") return { shown: differences, folded: distinct(doubts) };
  if (one.status === "matched") return { shown: [], folded: identity };
  if (one.status === "unsure" && doubtOf(one) === "unconfirmed") {
    return { shown: [], folded: distinct([...doubts, ...identity]) };
  }
  return { shown: [...differences, ...identity], folded: distinct(besides) };
}

function distinct(rows: Row[]): Row[] {
  return rows.filter((one, at) => rows.findIndex((other) => other.key === one.key) === at);
}

function differencesOf(one: ComparedInvoice): Row[] {
  return [
    ...one.differences.map((finding) => row(finding, true)),
    ...one.lines.flatMap((line) =>
      line.status === "missing_left" || line.status === "missing_right"
        ? entries(COLUMNS).map(([field]) => row(lineAs(line, field), true, line))
        : line.differences.map((finding) => row(finding, true, line)),
    ),
  ];
}

/** The line as a question of its own, beside any about its description. */
function asWhole(line: ComparedLine): Row {
  const finding = { ...lineAs(line, "description"), why: line.reasons.join(". ") };
  const made = row(finding, false, line);
  return { ...made, key: `${made.key}/whole`, name: lineName(line) };
}

function lineName(line: ComparedLine): string {
  const numbers = [line.left?.line, line.right?.line].filter((one) => one !== undefined);
  return `Line ${[...new Set(numbers)].join(" and ")}`;
}

function lineAs(line: ComparedLine, field: keyof typeof COLUMNS): Finding {
  return { field, left: line.left?.[field] ?? null, right: line.right?.[field] ?? null, why: null };
}

function row(finding: Finding, differs: boolean, line?: ComparedLine): Row {
  const where = line ? `${lineName(line)}, ` : "";
  const place = line ? `${line.left?.line ?? ""}-${line.right?.line ?? ""}` : "";
  const name = NAMES[finding.field] ?? finding.field;
  return { ...finding, differs, key: `${place}/${finding.field}`, name: where + name };
}

const MONEY = new Set(["subtotal", "tax", "total", "unit_price", "amount"]);

/** Both values as text. 327.6 is shown as 327.60 beside 372.60, which is the same amount. */
export function texts({ field, left, right }: Finding): Record<Side, string | null> {
  const values = { left: left?.value ?? null, right: right?.value ?? null };
  if (!MONEY.has(field)) return values;
  const decimals = (text: string | null) => text?.split(".")[1]?.length ?? 0;
  const most = Math.max(decimals(values.left), decimals(values.right));
  const padded = (text: string | null) => {
    const missing = most - decimals(text);
    if (text === null || missing === 0) return text;
    return (text.includes(".") ? text : `${text}.`) + "0".repeat(missing);
  };
  return { left: padded(values.left), right: padded(values.right) };
}

/** "CR-0077", or both numbers when they differ. */
export function titleOf({ left, right }: Pick<ComparedInvoice, Side>): string {
  const numbers = [left, right].flatMap((one) => one?.invoice_number.value ?? []);
  return [...new Set(numbers)].join(" and ") || "Invoice without a number";
}

export function supplierOf({ left, right }: Pick<ComparedInvoice, Side>): string | null {
  return left?.supplier.value ?? right?.supplier.value ?? null;
}

export function placeName(place: Place | null): string | null {
  if (!place) return null;
  return place.kind === "page" ? `Page ${place.page}` : `Cell ${place.cell}`;
}

/** Which files still have values that nobody confirmed, so that checking them would help. */
export function sidesToCheck(invoices: ComparedInvoice[]): Side[] {
  const findings = invoices.flatMap((one) => [
    ...one.differences,
    ...one.doubts,
    ...one.lines.flatMap((line) => [...line.differences, ...line.doubts]),
  ]);
  return SIDES.map(([side]) => side).filter((side) =>
    findings.some((finding) => finding[side]?.status === "needs_review"),
  );
}

/** "Supplier, Date and 3 more" */
export function few(names: string[]): string {
  if (names.length <= 3) return names.join(", ");
  return `${names.slice(0, 2).join(", ")} and ${names.length - 2} more`;
}

