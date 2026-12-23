"use client";

import { type ReactNode, useId } from "react";

import {
  type ComparedInvoice,
  type Comparison,
  type Decision,
  few,
  type InvoiceSeen,
  placeName,
  type Row,
  rowsOf,
  type Side,
  supplierOf,
  titleOf,
} from "@/lib/comparisons";
import { count } from "@/lib/documents";

import { Values } from "./values";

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
  return (
    <article className="entry" data-found={one.status} aria-labelledby={`${id}title`}>
      <Heading
        data-left={one.left?.position}
        data-right={one.right?.position}
        tabIndex={-1}
        aria-describedby={`${id}said`}
      >
        <span id={`${id}title`}>{title}</span>{" "}
        {supplier && <span className="quiet">{supplier}</span>}
      </Heading>
      {one.lines_compared > 0 && (
        <p className="quiet">{count(one.lines_compared, "line")} compared too</p>
      )}
      {one.notes.map((note) => (
        <p key={note} className="quiet">
          {note}
        </p>
      ))}
      {one.reasons.length > 0 && (
        <ul className="reasons">
          {one.reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      )}
      {shown.length > 0 && table(shown)}
      {folded.length > 0 && (
        <details>
          <summary>{summary}</summary>
          {table(folded, true)}
          {quiet && question}
        </details>
      )}
      {!(quiet && folded.length > 0) && question}
      <div id={`${id}said`}>
        {said.map((pair) => (
          <div key={`${pair.left}-${pair.right}`} className="said">
            <span>{inWords(pair, one, within)}</span>
            {within.current && (
              <button
                type="button"
                className="plain"
                aria-disabled={busy}
                aria-label={`Undo what you said about ${named(within, "left", pair.left)} and ${named(within, "right", pair.right)}`}
                onClick={() => deciding.decide(pair.left, pair.right, null)}
              >
                Undo
              </button>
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
    <p role="alert" className="problem">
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
    <div className="candidates">
      <p>Which one is it on the {away}?</p>
      <ul>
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
    <div className="ask" role="group" aria-labelledby={id}>
      <p id={id}>{what}</p>
      <div className="answers">
        <button type="button" className="plain" aria-disabled={busy} onClick={() => say(true)}>
          {yes}
        </button>
        <button type="button" className="plain" aria-disabled={busy} onClick={() => say(false)}>
          {no}
        </button>
      </div>
      {children}
    </div>
  );
}
