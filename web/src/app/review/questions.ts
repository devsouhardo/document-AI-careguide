import { isBeingRead } from "@/lib/documents";
import { plainly } from "@/lib/reasons";
import {
  type Check,
  COLUMNS,
  empty,
  entries,
  FIELDS,
  type Invoice,
  listed,
  type LostCorrection,
  NAMES,
  type Place,
  type Results,
  settledBy,
  type Suggestion,
  type Value,
} from "@/lib/results";

const NOTHING_ELSE = "There was nothing else in the file to check it against";

/** One value to look at, or one doubt about a whole invoice. */
export interface Item {
  /** Stays the same when the file is put together again, unlike the invoice's ID. */
  key: string;
  /** Whether it waits for a person. */
  open: boolean;
  /** Confirmed or decided. While the file is being read, a value can be neither open nor settled. */
  settled: boolean;
  name: string;
  /** "Invoice 2, line 3", or nothing when there is only one invoice. */
  where: string;
  shown: string;
  why: string[];
  /** What to look at. Null when nothing was found on the page. */
  place: Place | null;
  pages: number[];
  invoice?: Invoice;
  /** Where the invoice is, when it shares its page and the value has no spot of its own. */
  area?: Place | null;
  /** What tells it from the other invoice on its page. */
  shares?: boolean;
  /** What the API calls it. */
  field?: string;
  line?: number;
  value?: Value;
  lost?: LostCorrection;
  /** What an answer about it settled besides, or which answer settled it. */
  note?: string;
  /** The values that one answer covers. All of them are shown. */
  together?: Item[];
  /** What agents would put here instead. Only for a value that waits for a person. */
  suggestions?: Suggestion[];
  /** The key of the joint question this value is part of, so that it isn't counted twice. */
  askedIn?: string;
}

/**
 * Every value in reading order. The open ones are the same that `to_review` counts, see
 * docs/documents.md, except those that are `askedIn` a joint question.
 */
export function itemsOf({ invoices, status, lost_corrections: lost }: Results): Item[] {
  const asking = !isBeingRead({ status });
  const seen = new Map<string, number>();
  const items = [
    ...lost.map(gone),
    ...invoices.flatMap((invoice, index) => {
      // Two invoices can be on one page.
      const page = String(invoice.pages[0] ?? "file");
      const nth = (seen.get(page) ?? 0) + 1;
      seen.set(page, nth);
      const number = invoices.length > 1 ? `Invoice ${index + 1}` : "";
      return inInvoice(invoice, `${page}.${nth}`, number, asking);
    }),
  ];
  return onceForEachName(
    items.map((item) => ({ ...item, note: noteOn(item, invoices), ...besideOthers(item, invoices) })),
  );
}

/** Says which one is meant when several invoices are on the page that is shown. */
function besideOthers({ invoice, place, pages }: Item, invoices: Invoice[]): Partial<Item> {
  const page = place?.kind === "page" ? place.page : pages[0];
  if (!invoice || page === undefined || place?.kind === "cell") return {};
  const shares = invoices.some((one) => one.id !== invoice.id && one.pages.includes(page));
  if (!shares) return {};
  const lines = Array.isArray(invoice.line_items) ? invoice.line_items : [];
  const values = [
    ...entries(FIELDS).map(([field]) => invoice[field]),
    ...lines.flatMap((line) => entries(COLUMNS).map(([field]) => line[field])),
  ];
  const isMarked = place?.kind === "page" && place.box;
  return { shares, area: isMarked ? null : around(values, page) };
}

/** Which answer settled this supplier, or what an answer about it settled besides. */
function noteOn({ field, value }: Item, invoices: Invoice[]): string | undefined {
  if (field !== "supplier" || !value?.decision) return undefined;
  const settled = settledBy(invoices, value);
  if (settled) return settled;
  const { id } = value.decision;
  const covered = invoices.flatMap(({ supplier }, index) =>
    supplier.decision?.because_of === id ? [index + 1] : [],
  );
  if (covered.length === 0) return undefined;
  const which = `invoice${covered.length === 1 ? "" : "s"} ${listed(covered)}`;
  return `Your answer also settled ${which}. If you change it, you are asked about ${
    covered.length === 1 ? "that one" : "those"
  } again`;
}

/** Puts one question before the first supplier of those with exactly the same name. */
function onceForEachName(items: Item[]): Item[] {
  const names = Map.groupBy(
    items.filter((item) => item.open && onlyUnconfirmed(item)),
    (item) => item.shown,
  );
  const joint = new Map<Item, Item>();
  for (const [name, together] of names) {
    const [first] = together;
    if (!first || together.length < 2) continue;
    const pages = together.flatMap(({ place }) => (place?.kind === "page" ? [place.page] : []));
    const question: Item = {
      key: `supplier/${name}`,
      open: true,
      settled: false,
      name: first.name,
      where: whereAll(together),
      shown: name,
      why: [
        "Each of these invoices shows exactly this name, and there was nothing else in the file to check it against",
      ],
      place: first.place,
      pages: [...new Set(pages)],
      invoice: first.invoice,
      // What a link to this question calls it. One to the supplier itself opens it alone.
      field: "same_supplier",
      together,
    };
    for (const item of together) joint.set(item, question);
  }
  return items.flatMap((item) => {
    const question = joint.get(item);
    if (!question) return [item];
    const others = question.together?.filter((one) => one !== item) ?? [];
    const alone = {
      ...item,
      askedIn: question.key,
      why: [...item.why, `${whereAll(others)} ${others.length === 1 ? "has" : "have"} the same ` +
        "name. Your answer here is only about this one"],
    };
    return question.together?.[0] === item ? [question, alone] : [alone];
  });
}

/** "Invoices 1, 2 and 7" */
export function whereAll(items: Item[]): string {
  const numbers = items.map(({ where }) => where.replace("Invoice ", ""));
  return `Invoice${numbers.length === 1 ? "" : "s"} ${listed(numbers)}`;
}

/** The same rule as `asked_once` in api/app/checks/suppliers.py. */
function onlyUnconfirmed({ field, value }: Item): boolean {
  const checks = value?.checks ?? [];
  return (
    field === "supplier" &&
    value?.kind === "printed" &&
    value.place?.kind === "page" &&
    value.place.box !== null &&
    checks.some(({ name, result }) => name === "as_printed" && result === "pass") &&
    checks.every(({ result }) => result !== "fail")
  );
}

function inInvoice(invoice: Invoice, id: string, number: string, asking: boolean): Item[] {
  const { pages } = invoice;
  const one = (field: string, name: string, value: Value, line?: number): Item => ({
    key: `${id}/${line ?? ""}/${field}`,
    open: asking && value.status === "needs_review",
    settled: value.status === "confirmed",
    name,
    where: [number, line && `Line ${line}`].filter(Boolean).join(", "),
    shown: value.kind === "empty" ? empty(value) : (value.value ?? ""),
    why: why(value),
    place: value.place ?? null,
    pages,
    invoice,
    field,
    line,
    value,
    suggestions: invoice.suggestions?.filter(
      (one) => asking && one.field === field && one.line === (line ?? null),
    ),
  });

  const doubts = invoice.checks.filter(({ result, name }) => {
    return result === "fail" && name !== "duplicate";
  });
  const whole: Item[] = doubts.length
    ? [
        {
          key: `${id}//checks`,
          open: asking && !invoice.decision,
          settled: Boolean(invoice.decision),
          name: "The whole invoice",
          where: number,
          shown: pages.length > 1 ? `Pages ${pages.join(", ")}` : `Page ${pages[0] ?? ""}`,
          why: details(doubts),
          place: null,
          pages,
          invoice,
          field: "checks",
        },
      ]
    : [];
  const lines = Array.isArray(invoice.line_items)
    ? invoice.line_items.flatMap((line, index) =>
        entries(COLUMNS).map(([field, name]) => one(field, name, line[field], index + 1)),
      )
    : [one("line_items", "Lines", invoice.line_items)];
  return [
    ...whole,
    ...entries(FIELDS).map(([field, name]) => one(field, name, invoice[field])),
    ...asOneQuestion(lines, `${id}//lines`, number),
  ];
}

/** Puts one question before the lines when several values lack nothing but a column heading. */
function asOneQuestion(lines: Item[], key: string, where: string): Item[] {
  const together = lines.filter((item) => item.open && item.value && onlyHeadings(item));
  const [first] = together;
  if (!first || together.length < 2) return lines;
  const count = new Set(together.map((item) => item.line)).size;
  const joint: Item = {
    key,
    open: true,
    settled: false,
    name: count === 1 ? "A line without column headings" : "Lines without column headings",
    where,
    shown: `${together.length} values in ${count} ${count === 1 ? "line" : "lines"}`,
    why: ["There are no column headings, so nothing on the page says what these values are"],
    place: around(lines),
    pages: first.pages,
    invoice: first.invoice,
    // What a link to this question calls it.
    field: "same_lines",
    together,
  };
  return [joint, ...lines.map((item) => (together.includes(item) ? { ...item, askedIn: key } : item))];
}

/** The same rule as `asked_together` in api/app/checks/layout.py. */
function onlyHeadings({ line, value }: Item): boolean {
  const checks = value?.checks ?? [];
  return (
    line !== undefined &&
    (value?.kind === "printed" || value?.reason === "not_printed") &&
    checks.some(({ name, result }) => name === "layout" && result === "not_checked") &&
    checks.every(({ result }) => result !== "fail")
  );
}

/** The part of one page that these values take up. Without a page, it is that of the first one. */
function around(items: { place?: Place | null }[], on?: number): Place | null {
  const places = items.flatMap(({ place }) => (place?.kind === "page" && place.box ? [place] : []));
  const page = on ?? places[0]?.page;
  if (!page || !places.some((place) => place.page === page)) return null;
  const boxes = places.flatMap((place) => (place.page === page && place.box ? [place.box] : []));
  return {
    kind: "page",
    page,
    box: {
      left: Math.min(...boxes.map((box) => box.left)),
      top: Math.min(...boxes.map((box) => box.top)),
      right: Math.max(...boxes.map((box) => box.right)),
      bottom: Math.max(...boxes.map((box) => box.bottom)),
    },
  };
}

/** Why a person is asked, in words. */
function why(value: Value): string[] {
  const checks = value.checks ?? [];
  const failed = details(checks.filter((check) => check.result === "fail"));
  if (failed.length > 0) return failed;
  if (value.kind === "calculated") return ["It was worked out from the other amounts"];
  if (value.place?.kind === "page" && !value.place.box && value.kind === "printed") {
    return ["This text wasn’t found on the page"];
  }
  const unchecked = details(checks.filter((check) => check.result === "not_checked"));
  if (value.kind === "empty" && value.reason !== "not_printed") {
    const why = value.printed
      ? `The page shows “${value.printed}”, and it isn’t certain what that stands for`
      : "There may be a value here that couldn’t be read";
    return [why, ...unchecked];
  }
  if (value.kind === "empty") return ["None was found, but one may have been missed", ...unchecked];
  return [NOTHING_ELSE, ...unchecked];
}

function details(checks: Check[]): string[] {
  return [...new Set(checks.flatMap(({ detail }) => (detail ? [plainly(detail)] : [])))];
}

function gone(one: LostCorrection): Item {
  const said = (value: string | null) => value ?? "nothing";
  return {
    key: `lost/${one.id}`,
    open: true,
    settled: false,
    name: `Your correction of “${NAMES[one.field] ?? one.field}”`,
    where: "",
    shown: said(one.value),
    why: [
      `You changed ${said(one.before)} to ${said(one.value)}. When the file was read again, that ` +
        "value was no longer there",
    ],
    place: one.cell
      ? { kind: "cell", sheet: one.sheet, cell: one.cell }
      : one.page
        ? { kind: "page", page: one.page, box: null }
        : null,
    pages: one.page ? [one.page] : [],
    lost: one,
  };
}

/**
 * The same value after the file was put together again, or null when that isn't certain. Its key
 * says little then: an invoice that is joined into an earlier one leaves its key to the next. So it
 * must be the same text of the same field, at the same spot, and only one may fit.
 */
export function sameValue(items: Item[], before: Item): Item | null {
  const known = items.find((one) => one.key === before.key && one.invoice?.id === before.invoice?.id);
  if (known) return known;
  const spot = spotOf(before);
  const found = spot === null ? [] : items.filter((one) => spotOf(one) === spot);
  return found.length === 1 ? (found[0] ?? null) : null;
}

function spotOf({ value, field, line, place }: Item): string | null {
  if (!value || !place || (place.kind === "page" && !place.box)) return null;
  const where =
    place.kind === "page"
      ? [place.page, place.box?.left, place.box?.top, place.box?.right, place.box?.bottom]
      : [place.sheet, place.cell];
  return JSON.stringify([field, line !== undefined, value.printed, ...where]);
}

/**
 * The address of a question. In the file, the same address leads to its value. `look` is the one to
 * begin with, of several invoices that are asked about together.
 */
export function questionAt(
  id: string,
  { invoice, field, line }: Item,
  { page = "review", look }: { page?: string; look?: string } = {},
): string {
  const query = new URLSearchParams({ id });
  if (invoice && field) {
    query.set("invoice", invoice.id);
    query.set("field", field);
    if (line !== undefined) query.set("line", String(line));
    if (look && look !== invoice.id) query.set("look", look);
  }
  return `/${page}?${query}`;
}

/** The next open one after this, then from the start. Skipped ones come only when asked for. */
export function nextOpen(items: Item[], after: string | null, skipped: Set<string>): Item | null {
  const at = items.findIndex((item) => item.key === after);
  const inTurn = [...items.slice(at + 1), ...items.slice(0, at + 1)];
  return inTurn.find((item) => item.open && !item.askedIn && !skipped.has(item.key)) ?? null;
}
