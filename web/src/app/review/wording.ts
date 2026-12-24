import { count } from "@/lib/documents";
import { listed } from "@/lib/results";

import type { Item } from "./questions";

/** A question, and what each answer to it does. */
export interface Wording {
  question: string;
  /** What to compare. */
  look: string;
  /** The same while a person types, when nothing is left to compare. */
  typing?: string;
  /** The answer that keeps what is shown. */
  yes: string;
  /** The answer that lets a person type. Null when this can't be put right on the card. */
  no: string | null;
  /** When nothing could be read, typing it in is the usual answer. */
  isTyping?: boolean;
  /** What to do about a value that is wrong, when `no` can't. */
  otherwise?: string;
  /** Whether that is done on the page of the file. */
  onFilePage?: boolean;
}

/** What each field is called in the middle of a sentence. */
const THINGS: Record<string, string> = {
  invoice_number: "invoice number",
  invoice_date: "invoice date",
  supplier: "supplier",
  customer: "customer",
  currency: "currency",
  subtotal: "subtotal",
  tax: "tax amount",
  total: "total",
  description: "description",
  quantity: "quantity",
  unit_price: "unit price",
  amount: "amount",
};

const RIGHT = { yes: "Yes, it's right", no: "No, change it" };

/** The question for one item that is open. The kinds are listed in docs/review.md. */
export function wordingOf(item: Item): Wording {
  const { field = "", value, together, lost, pages, line } = item;
  if (lost) {
    return {
      question: "Do you still need this correction?",
      look: "If you do, look for the value under “All values” and change it there.",
      yes: "Remove this note",
      no: null,
    };
  }
  if (together?.[0]?.field === "supplier") {
    const all = together.length === 2 ? "both" : `all ${together.length}`;
    return {
      question: `Is this the right supplier for ${all} invoices?`,
      look: "Press an invoice to see it on its page:",
      yes: `Yes, for ${all}`,
      no: null,
    };
  }
  if (together) {
    const lines = new Set(together.map((one) => one.line)).size;
    return {
      question: lines === 1 ? "Is this line right?" : "Are these lines right?",
      look: "Compare the underlined values with the page.",
      yes: lines === 1 ? "Yes, all of it" : "Yes, all of them",
      no: null,
      otherwise: "If one is wrong, choose it to change it.",
    };
  }
  if (field === "checks") {
    return {
      question: "Is this invoice right as it is?",
      look: `Look at ${pagesOf(pages)}, and at what was read from ${pages.length > 1 ? "them" : "it"}.`,
      yes: "Yes, it's fine",
      no: null,
      otherwise: "If pages are missing or don't belong to it, join or split them on the page of the file.",
      onFilePage: true,
    };
  }
  if (field === "line_items") {
    return {
      question: "Does this invoice really have no lines?",
      look: `Look for them ${spotOf(item).join(" ")}.`,
      yes: "Yes, there are none",
      no: null,
      otherwise:
        "Lines can't be added here. If there are some, have the file read again, under “More” on its page.",
      onFilePage: true,
    };
  }
  const thing = thingOf(item);
  if (value?.kind === "calculated") {
    return {
      question: `No ${thing} is printed. Is this one right?`,
      look: pages.length ? `Compare it with the other amounts on ${pagesOf(pages)}.` : "Compare it with the other amounts.",
      ...RIGHT,
    };
  }
  if (value?.kind === "empty" && value.reason === "not_printed") {
    return {
      question: `Is there really no ${thing} ${line ? "for this line" : "on this invoice"}?`,
      look: `Look for it ${spotOf(item).join(" ")}.`,
      yes: "Yes, there is none",
      no: "No, type it in",
    };
  }
  if (value?.kind === "empty") {
    return {
      question: `What is the ${thing}?`,
      look: `Look for it ${spotOf(item).join(" ")}.`,
      yes: "Leave it empty",
      no: "Type it in",
      isTyping: true,
    };
  }
  return {
    question: `Is this the right ${thing}?`,
    look: `Compare it with ${spotOf(item)[1]}.`,
    typing: `Type it as it is printed ${spotOf(item).join(" ")}.`,
    ...RIGHT,
  };
}

/** What it is called where a person types it. */
export function thingOf({ field = "", name }: Item): string {
  return THINGS[field] ?? name.toLowerCase();
}

const AMOUNT = "With a point for the cents, such as 1234.50";

/** How to write what the API reads in one way only. */
export const HOW: Record<string, string> = {
  invoice_date: "Year-month-day, such as 2026-03-14",
  currency: "Three letters, such as USD",
  subtotal: AMOUNT,
  tax: AMOUNT,
  total: AMOUNT,
  unit_price: AMOUNT,
  amount: AMOUNT,
};

/** Where to look, with the word that comes before it. */
function spotOf({ place, pages }: Item): [before: string, spot: string] {
  if (place?.kind === "cell") return ["in", "the marked cell"];
  if (place?.box) return ["at", `the marked spot on page ${place.page}`];
  if (pages.length === 0) return ["in", "the spreadsheet"];
  return ["on", pagesOf(place ? [place.page] : pages)];
}

/** "Invoice 2 from Northwind, page 3", because a number alone says little about which one it is. */
export function whichOne({ invoice, field, line, where, place, pages, together, lost, shares }: Item): string {
  if (lost) return pages.length ? `P${pagesOf(pages).slice(1)}` : "";
  if (!invoice || together?.[0]?.field === "supplier") return where;
  const number = where.match(/Invoice \d+/)?.[0] ?? "Invoice";
  // Not while the question is whether that is the supplier.
  const from = field !== "supplier" && invoice.supplier.value;
  const on = place?.kind === "page" ? [place.page] : pages;
  // Another invoice is on the same page, often from the same supplier.
  const { invoice_date: date, total } = invoice;
  const dated = shares && field !== "invoice_date" && date.printed && `dated ${date.printed}`;
  const sum = shares && field !== "total" && total.printed && `total ${total.printed}`;
  const all = [`${number}${from ? ` from ${from}` : ""}`, dated, sum, on.length > 0 && pagesOf(on), line && `line ${line}`];
  return all.filter(Boolean).join(", ");
}

/** "page 3", "pages 3 and 4", or "20 pages, from 3 to 22" */
function pagesOf(pages: number[]): string {
  if (pages.length > 4) return `${count(pages.length, "page")}, from ${pages[0]} to ${pages.at(-1)}`;
  return `${pages.length === 1 ? "page" : "pages"} ${listed(pages)}`;
}
