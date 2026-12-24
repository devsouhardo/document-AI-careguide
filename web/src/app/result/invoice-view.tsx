"use client";

import { cn } from "cn";
import Link from "next/link";
import type { ReactNode } from "react";

import { Button, buttonVariants } from "@/components/ui/button";
import { plainly } from "@/lib/reasons";
import {
  COLUMNS,
  empty,
  entries,
  FIELDS,
  type Invoice,
  type Line,
  listed,
  NAMES,
  settledBy,
  type Value,
} from "@/lib/results";

import { Dot } from "./dot";
import type { PageChoice } from "./use-page-choice";

/** Which value is marked on the page, and how another one gets marked. */
export interface Marking {
  marked: Value | null;
  onPoint: (value: Value | null) => void;
  onPick: (value: Value) => void;
}

const ABOUT = ["invoice_number", "invoice_date", "customer", "currency"] as const;
const SUMS = ["subtotal", "tax", "total"] as const;

/** Everything that was read from one invoice. */
export function InvoiceView({
  invoices,
  index,
  asking,
  marking,
  question,
  busy,
  onChoose,
}: {
  invoices: Invoice[];
  index: number;
  /** False while the file is being read. Until then nothing is asked about any value. */
  asking: boolean;
  marking: Marking;
  /** Where the first question about it is asked. */
  question: string | null;
  busy: boolean;
  onChoose: (page: number, choice: PageChoice) => void;
}) {
  const invoice = invoices[index];
  if (!invoice) return null;
  const { supplier, total, currency, line_items: lines, pages } = invoice;
  const show = (value: Value) => <Shown value={value} asking={asking} marking={marking} />;
  const where = [
    invoices.length > 1 && `Invoice ${index + 1} of ${invoices.length}`,
    pages.length > 0 && `${pages.length > 1 ? "pages" : "page"} ${listed(pages)}`,
  ].filter(Boolean);
  return (
    <section aria-label={`Invoice ${index + 1}`} className="min-w-0">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h2 className="m-0 -ml-2 text-lg leading-snug font-semibold tracking-tight">
            {supplier.kind === "empty" && (
              <span className="pl-2 text-muted-foreground">{FIELDS.supplier}: </span>
            )}
            {show(supplier)}
          </h2>
          <Notes value={supplier} note={settledBy(invoices, supplier)} />
          {where.length > 0 && (
            <p className="m-0 text-sm text-muted-foreground first-letter:uppercase">
              {where.join(", ")}
            </p>
          )}
        </div>
        {total.kind !== "empty" && (
          // Said again below, where it can be marked.
          <p aria-hidden="true" className="m-0 text-right text-xl font-semibold tracking-tight tabular-nums">
            {total.value}{" "}
            <span className="text-sm font-normal text-muted-foreground">{currency.value}</span>
          </p>
        )}
      </div>
      <Doubts invoice={invoice} asking={asking} question={question} />
      <dl className="my-4 grid grid-cols-2 gap-x-4 gap-y-3">
        {ABOUT.map((field) => (
          <div key={field} className="min-w-0">
            <dt className="text-[0.8125rem] text-muted-foreground">{FIELDS[field]}</dt>
            <dd className="m-0 -ml-2">
              {show(invoice[field])}
              <Notes value={invoice[field]} />
            </dd>
          </div>
        ))}
      </dl>
      {Array.isArray(lines) ? (
        <Lines lines={lines} name={`Lines of invoice ${index + 1}`} show={show} />
      ) : (
        <p className="m-0 text-muted-foreground">No lines: {empty(lines)}</p>
      )}
      <dl className="mt-2 -mr-2 mb-0 ml-auto grid max-w-72 gap-0.5 tabular-nums">
        {SUMS.map((field) => (
          <div
            key={field}
            className={cn("flex items-start justify-between gap-4", field === "total" && "font-semibold")}
          >
            <dt className="py-0.5 pl-2">{FIELDS[field]}</dt>
            <dd className="m-0 min-w-0 text-right">
              {show(invoice[field])}
              <Notes value={invoice[field]} />
            </dd>
          </div>
        ))}
      </dl>
      <Borders invoice={invoice} before={invoices[index - 1]} busy={busy} onChoose={onChoose} />
    </section>
  );
}

function Lines({
  lines,
  name,
  show,
}: {
  lines: Line[];
  name: string;
  show: (value: Value) => ReactNode;
}) {
  return (
    <div className="-mx-2 overflow-x-auto" role="region" aria-label={name} tabIndex={0}>
      <table className="w-full border-collapse text-[0.9375rem] tabular-nums">
        <thead>
          <tr className="border-0 border-b border-solid border-border">
            {entries(COLUMNS).map(([field, column]) => (
              <th
                key={field}
                scope="col"
                className="px-2 py-1.5 text-right text-[0.8125rem] font-normal text-muted-foreground first:text-left"
              >
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {lines.map((line, index) => (
            <tr key={index} className="border-0 border-b border-solid border-border">
              {entries(COLUMNS).map(([field]) => (
                <td key={field} className="px-0 py-1 text-right align-top first:text-left">
                  {show(line[field])}
                  <Notes value={line[field]} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The value, or why there is none. An empty value never looks like a zero. Pressing it shows where
 * it was read. */
function Shown({ value, asking, marking }: { value: Value; asking: boolean; marking: Marking }) {
  const isOpen = asking && value.status === "needs_review";
  const text = (
    <span
      className={cn(
        value.kind === "empty" && "text-muted-foreground",
        isOpen && "underline decoration-attention decoration-dotted decoration-2 underline-offset-4",
      )}
    >
      {value.kind === "empty" ? empty(value) : value.value}
    </span>
  );
  const { place } = value;
  const isMarked = marking.marked === value;
  const box = "inline-block max-w-full rounded-md px-2 py-0.5 wrap-break-word";
  if (!place || (place.kind === "page" && !place.box)) return <span className={box}>{text}</span>;
  return (
    <button
      type="button"
      title="Show where this was read"
      aria-pressed={isMarked}
      onPointerEnter={(event) => event.pointerType === "mouse" && marking.onPoint(value)}
      onPointerLeave={() => marking.onPoint(null)}
      onClick={() => marking.onPick(value)}
      className={cn(
        box,
        "bg-transparent text-left text-[length:inherit] leading-[inherit] [font-weight:inherit] text-foreground hover:bg-muted",
        isMarked && "bg-muted",
      )}
    >
      {text}
    </button>
  );
}

/** What there is to know about a value besides itself. */
function Notes({ value, note = null }: { value: Value; note?: string | null }) {
  const small = "block px-2 text-[0.8125rem] leading-snug font-normal text-muted-foreground";
  return (
    <>
      {value.kind === "calculated" && (
        <small className={small}>Worked out, not printed</small>
      )}
      {note && <small className={small}>{note}</small>}
    </>
  );
}

/**
 * What speaks against the invoice, in one place and each thing once. Beside every value, the same
 * few words would be all over the page.
 */
function Doubts({
  invoice,
  asking,
  question,
}: {
  invoice: Invoice;
  asking: boolean;
  question: string | null;
}) {
  const { line_items: lines } = invoice;
  const values: [string, Value][] = [
    ...entries(FIELDS).map(([field, name]): [string, Value] => [name, invoice[field]]),
    ...(Array.isArray(lines)
      ? lines.flatMap((line) =>
          entries(COLUMNS).map(([field]): [string, Value] => [NAMES.line_items ?? "", line[field]]),
        )
      : [[NAMES.line_items ?? "", lines] satisfies [string, Value]]),
  ];
  const whole = invoice.checks.flatMap(({ result, detail }) =>
    result === "fail" && detail ? [plainly(detail)] : [],
  );
  const reasons = new Map<string, Set<string>>();
  const unconfirmed = new Set<string>();
  for (const [name, value] of values) {
    const detail = value.checks?.find((check) => check.result === "fail")?.detail;
    if (detail) {
      const said = plainly(detail);
      reasons.set(said, (reasons.get(said) ?? new Set()).add(name));
    } else if (asking && value.status === "needs_review") unconfirmed.add(name);
  }
  if (whole.length + reasons.size + unconfirmed.size === 0) return null;
  const isAsked = asking && (unconfirmed.size > 0 || values.some(([, one]) => one.status === "needs_review"));
  return (
    <div className="mt-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-2.5 rounded-lg bg-card px-3.5 py-3 text-sm shadow-sheet">
      <div className="min-w-0">
        <h3 className="m-0 flex items-center gap-2 text-sm font-medium">
          <Dot />
          {isAsked ? "To check" : "Good to know"}
        </h3>
        <ul className="m-0 mt-1.5 grid list-none gap-1 p-0 pl-3.5 text-muted-foreground">
          {whole.map((detail) => (
            <li key={detail}>{detail}</li>
          ))}
          {[...reasons].map(([detail, names]) => (
            <li key={detail}>
              <span className="text-foreground">{listed([...names])}:</span> {detail}
            </li>
          ))}
          {unconfirmed.size > 0 && (
            <li>
              <span className="text-foreground">{listed([...unconfirmed])}:</span> Not confirmed yet
            </li>
          )}
        </ul>
      </div>
      {question && (
        <Link href={question} className={buttonVariants({ variant: "outline", size: "sm" })}>
          Check this invoice
        </Link>
      )}
    </div>
  );
}

/** Where the invoice begins and ends, for when its pages were put together wrongly. */
function Borders({
  invoice: { pages },
  before,
  busy,
  onChoose,
}: {
  invoice: Invoice;
  before: Invoice | undefined;
  busy: boolean;
  onChoose: (page: number, choice: PageChoice) => void;
}) {
  const [first, ...others] = pages;
  if (first === undefined) return null;
  const follows = before?.pages.at(-1) === first - 1;
  if (!follows && others.length === 0) return null;
  return (
    <div className="mt-5 grid gap-2 border-0 border-t border-solid border-border pt-4 text-sm text-muted-foreground">
      {follows && (
        <Border
          question={`Really part of the invoice on page ${first - 1}?`}
          answer={`Join with page ${first - 1}`}
          busy={busy}
          onClick={() => onChoose(first, "join")}
        />
      )}
      {others.map((page) => (
        <Border
          key={page}
          question={`Does another invoice begin on page ${page}?`}
          answer={`Split before page ${page}`}
          busy={busy}
          onClick={() => onChoose(page, "split")}
        />
      ))}
    </div>
  );
}

function Border({
  question,
  answer,
  busy,
  onClick,
}: {
  question: string;
  answer: string;
  busy: boolean;
  onClick: () => void;
}) {
  return (
    <div className="flex items-center justify-between gap-3">
      <span>{question}</span>
      <Button variant="outline" size="sm" disabled={busy} onClick={onClick}>
        {answer}
      </Button>
    </div>
  );
}
