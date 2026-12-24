"use client";

import { cn } from "cn";
import { type ReactNode, useId, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  type ComparedInvoice,
  type Comparison,
  type Decision,
  few,
  type InvoiceSeen,
  placeName,
  type Row,
  rowsOf,
  type Seen,
  type Side,
  supplierOf,
  titleOf,
} from "@/lib/comparisons";
import { count } from "@/lib/documents";
import { empty } from "@/lib/results";
import { amountOf } from "@/lib/search";

import { ToCheck } from "../result/to-check";
import { Opener, pagesOf, Source, Values } from "./values";

/** One invoice of one file. Every invoice is in exactly one entry. */
export interface Spot {
  side: Side;
  position: number;
}

/** `from` is an invoice of the entry whose button was pressed. */
export type Decide = (from: Spot, left: number, right: number, same: boolean | null) => void;

/** Why a decision wasn't saved, and which one it was. */
export interface Problem {
  from: Spot;
  left: number;
  right: number;
  text: string;
}

interface Deciding {
  busy: boolean;
  problem: Problem | null;
  decide: (left: number, right: number, same: boolean | null) => void;
}

/** One invoice, on both sides or only one: what differs, what is unsure, and what to decide. */
export function Entry({
  of: one,
  within,
  level: Heading,
  busy,
  problem: anywhere,
  decide: decideFrom,
}: {
  of: ComparedInvoice;
  within: Comparison;
  level: "h3" | "h4";
  busy: boolean;
  problem: Problem | null;
  decide: Decide;
}) {
  const id = useId();
  const { shown, folded } = rowsOf(one);
  const [title, supplier] = [titleOf(one), supplierOf(one)];
  const table = (rows: Row[], grouped = false) => (
    <Values rows={rows} of={one} within={within} grouped={grouped} name={title} />
  );
  const isHere = anywhere && one[anywhere.from.side]?.position === anywhere.from.position;
  const problem = isHere ? anywhere : null;
  const deciding: Deciding = {
    busy,
    problem,
    decide: (left, right, same) => {
      const side = one.left ? "left" : "right";
      decideFrom({ side, position: one[side]?.position ?? 0 }, left, right, same);
    },
  };
  const asked = within.current ? pairsAsked(one, within.decisions) : [];
  const question = asked.length > 0 && (
    <Question of={one} within={within} pairs={asked} {...deciding} />
  );
  const said = saidAbout(one, within.decisions);
  // Its button is gone when the answer became outdated in the meantime.
  const homeless =
    problem &&
    !asked.some((pair) => isAbout(problem, pair)) &&
    !(within.current && said.some((pair) => isAbout(problem, pair)));
  const unconfirmed = folded.filter((row) => row.why);
  const summary =
    unconfirmed.length > 0
      ? `Not confirmed: ${few(unconfirmed.map((row) => row.name))}`
      : "Show both sides";
  // Without anything that differs, the question isn't pressing, so it is folded away too.
  const quiet = shown.length === 0;
  const side = one.left ? "left" : "right";
  const isAlone = !one.left || !one.right;
  const heading = (
    <Heading
      data-left={one.left?.position}
      data-right={one.right?.position}
      tabIndex={-1}
      aria-describedby={`${id}said`}
      className="m-0 min-w-0 text-[0.9375rem] font-semibold wrap-anywhere"
    >
      <span id={`${id}title`}>{title}</span>{" "}
      {supplier && <span className="font-normal text-muted-foreground">{supplier}</span>}
    </Heading>
  );
  return (
    <article
      data-found={one.status}
      aria-labelledby={`${id}title`}
      className="grid gap-2 bg-card px-4 py-3 sm:px-5"
    >
      {isAlone ? (
        <Alone of={one} within={within} side={side}>
          {heading}
        </Alone>
      ) : (
        heading
      )}
      {one.lines_compared > 0 && (
        <p className={QUIET}>{count(one.lines_compared, "line")} compared too</p>
      )}
      {one.notes.map((note) => (
        <p key={note} className={QUIET}>
          {note}
        </p>
      ))}
      {one.reasons.length > 0 && (
        <ul className="m-0 grid list-none gap-1 p-0 text-sm text-muted-foreground">
          {one.reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      )}
      {shown.length > 0 && !isAlone && table(shown)}
      {folded.length > 0 && (
        <details>
          <summary className="w-fit cursor-pointer rounded text-sm text-muted-foreground hover:text-foreground">
            {summary}
          </summary>
          <div className="mt-2">{table(folded, true)}</div>
          {quiet && question}
        </details>
      )}
      {!(quiet && folded.length > 0) && question}
      <div id={`${id}said`} className="grid gap-2 empty:hidden">
        {said.map((pair) => (
          <div key={`${pair.left}-${pair.right}`} className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
            <span>{inWords(pair, one, within)}</span>
            {within.current && (
              <Button
                variant="outline"
                size="sm"
                aria-disabled={busy}
                aria-label={`Undo what you said about ${named(within, "left", pair.left)} and ${named(within, "right", pair.right)}`}
                onClick={() => deciding.decide(pair.left, pair.right, null)}
              >
                Undo
              </Button>
            )}
            {within.current && <Failed problem={problem} pair={pair} />}
          </div>
        ))}
      </div>
      {homeless && <Failed problem={problem} pair={problem} />}
    </article>
  );
}

type Pair = Pick<Decision, Side>;

function isAbout(one: Pair, other: Pair): boolean {
  return one.left === other.left && one.right === other.right;
}

/** Beside the button that failed. */
function Failed({ problem, pair }: { problem: Problem | null; pair: Pair }) {
  if (!problem || !isAbout(problem, pair)) return null;
  return (
    <p role="alert" className="m-0 text-sm text-destructive">
      {problem.text}
    </p>
  );
}

/** What a person can still decide about this entry. */
function pairsAsked({ status, left, right, candidates }: ComparedInvoice, said: Decision[]): Pair[] {
  if (status !== "unsure") return [];
  if (left && right) {
    const pair = { left: left.position, right: right.position };
    return said.some((one) => isAbout(one, pair)) ? [] : [pair];
  }
  if (left) return candidates.map((other) => ({ left: left.position, right: other }));
  return right ? candidates.map((other) => ({ left: other, right: right.position })) : [];
}

/** Several can have the same number, so this also says which one it is in its file. */
function named(within: Comparison, side: Side, position: number): string {
  const one = find(within, side, position);
  const number = one ? titleOf({ left: one, right: null }) : "one";
  return `${number}, invoice ${position} on the ${side}`;
}

function saidAbout({ left, right }: ComparedInvoice, decisions: Decision[]): Decision[] {
  return decisions.filter((said) => said.left === left?.position || said.right === right?.position);
}

function inWords(said: Decision, one: ComparedInvoice, within: Comparison): string {
  if (said.same) {
    return `You said this is the same invoice in both files.${
      one.status === "unsure" ? " It stays unsure until its values are confirmed." : ""
    }`;
  }
  const away = one.left?.position === said.left ? "right" : "left";
  return `You said this isn’t the same as ${named(within, away, said[away])}.`;
}

function find({ invoices }: Comparison, side: Side, position: number): InvoiceSeen | undefined {
  return invoices.find((one) => one[side]?.position === position)?.[side] ?? undefined;
}

/** Whether two belong together. That says nothing about their values. */
function Question({
  of: { left, right },
  within,
  pairs,
  busy,
  problem,
  decide,
}: { of: ComparedInvoice; within: Comparison; pairs: Pair[] } & Deciding) {
  const ask = (pair: Pair, words: Record<"what" | "yes" | "no", string>) => (
    <Ask {...words} busy={busy} say={(same) => decide(pair.left, pair.right, same)}>
      <Failed problem={problem} pair={pair} />
    </Ask>
  );
  const [only] = pairs;
  if (left && right && only) {
    const what = "Is this the same invoice in both files?";
    return ask(only, { what, yes: "Yes, the same", no: "No, two invoices" });
  }
  const away = left ? "right" : "left";
  return (
    <div className="mt-1 text-sm">
      <p className="m-0 font-medium">Which one is it on the {away}?</p>
      <ul className="m-0 list-none divide-y divide-border p-0">
        {pairs.map((pair) => {
          const other = find(within, away, pair[away]);
          const what = other ? described(other) : named(within, away, pair[away]);
          return (
            <li key={pair[away]}>{ask(pair, { what, yes: "This one", no: "Not this one" })}</li>
          );
        })}
      </ul>
    </div>
  );
}

/** Enough to tell those apart that look alike, so also where it is. */
function described(one: InvoiceSeen): string {
  const place = one.invoice_number.place ?? one.total.place ?? one.supplier.place;
  return [
    titleOf({ left: null, right: one }),
    one.supplier.value,
    one.invoice_date.value,
    one.total.value ?? "No total",
    placeName(place),
  ]
    .filter(Boolean)
    .join(", ");
}

function Ask({
  what,
  yes,
  no,
  busy,
  say,
  children,
}: {
  what: string;
  yes: string;
  no: string;
  busy: boolean;
  say: (same: boolean) => void;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <div
      role="group"
      aria-labelledby={id}
      className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 py-2 text-sm"
    >
      <p id={id} className="m-0 min-w-0 wrap-anywhere">
        {what}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" size="sm" aria-disabled={busy} onClick={() => say(true)}>
          {yes}
        </Button>
        <Button variant="outline" size="sm" aria-disabled={busy} onClick={() => say(false)}>
          {no}
        </Button>
      </div>
      {children}
    </div>
  );
}

const QUIET = "m-0 text-sm text-muted-foreground";

/** An invoice of one file only, in one line. An empty second side would say nothing. */
function Alone({
  of: one,
  within,
  side,
  children,
}: {
  of: ComparedInvoice;
  within: Comparison;
  side: Side;
  children: ReactNode;
}) {
  const [isOpen, setIsOpen] = useState(false);
  const id = useId();
  const seen = one[side];
  if (!seen) return children;
  const { invoice_date: day, total } = seen;
  const shown = total.place ? total : (IDENTITY.map((name) => seen[name]).find((value) => value.place) ?? total);
  return (
    <>
      <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-6 gap-y-1 sm:grid-cols-[minmax(0,1fr)_7rem_9rem_7rem]">
        {children}
        <Fact name="Date" of={day} className="max-sm:row-start-2" />
        <Fact name="Total" of={total} text={amountOf({ value: total.value, printed: total.printed ?? null })} className="text-right font-semibold" />
        <div className="justify-self-end max-sm:row-start-2">
          {(shown.place !== null || pagesOf(seen).length > 0) && (
            <Opener
              isOpen={isOpen}
              panel={id}
              place={shown.place}
              onPress={() => setIsOpen(!isOpen)}
            />
          )}
        </div>
      </div>
      {isOpen && (
        <div className="sources">
          <Source id={id} seen={shown} side={side} of={one} within={within} />
        </div>
      )}
    </>
  );
}

const IDENTITY = ["invoice_number", "supplier", "invoice_date"] as const;

function Fact({
  name,
  of: seen,
  text = seen.value,
  className,
}: {
  name: string;
  of: Seen;
  text?: string | null;
  className?: string;
}) {
  return (
    <p className={cn("m-0 text-sm tabular-nums", className)}>
      <span className="sr-only">{name}: </span>
      {text ?? (
        <span className="font-normal text-muted-foreground">
          {name}: {empty(seen).toLowerCase()}
        </span>
      )}
      {seen.status === "needs_review" && <ToCheck />}
    </p>
  );
}
