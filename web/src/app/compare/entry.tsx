"use client";

import { useId } from "react";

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
  SIDES,
  supplierOf,
  titleOf,
} from "@/lib/comparisons";
import { count } from "@/lib/documents";

import { Values } from "./values";

type Decide = (left: number, right: number, same: boolean | null) => void;

/** One invoice, on both sides or only one: what differs, what is unsure, and what to decide. */
export function Entry({
  of: one,
  within,
  level: Heading,
  busy,
  decide,
}: {
  of: ComparedInvoice;
  within: Comparison;
  level: "h3" | "h4";
  busy: boolean;
  decide: Decide;
}) {
  const id = useId();
  const { shown, folded } = rowsOf(one);
  const [title, supplier] = [titleOf(one), supplierOf(one)];
  const table = (rows: Row[], grouped = false) => (
    <Values rows={rows} of={one} within={within} grouped={grouped} name={title} />
  );
  const question = within.current && one.status === "unsure" && (
    <Question of={one} within={within} busy={busy} decide={decide} />
  );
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
        // Every invoice is in one entry, so this names one place on the page.
        id={one.left ? `left-${one.left.position}` : `right-${one.right?.position}`}
        tabIndex={-1}
        aria-describedby={`${id}said`}
      >
        <span id={`${id}title`}>{title}</span>
        {supplier && <span className="quiet"> {supplier}</span>}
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
        {saidAbout(one, within.decisions).map((said) => (
          <p key={`${said.left}-${said.right}`} className="said">
            <span>{inWords(said, one, within)}</span>
            {within.current && (
              <button
                type="button"
                className="plain"
                disabled={busy}
                aria-label={`Undo what you said about ${title}`}
                onClick={() => decide(said.left, said.right, null)}
              >
                Undo
              </button>
            )}
          </p>
        ))}
      </div>
    </article>
  );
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
  const other = find(within, away, said[away]);
  const name = other ? titleOf({ left: null, right: other }) : "another one";
  return `You said this isn’t the same invoice as ${name} on the ${away}.`;
}

function find({ invoices }: Comparison, side: Side, position: number): InvoiceSeen | undefined {
  return invoices.find((one) => one[side]?.position === position)?.[side] ?? undefined;
}

/** Whether two belong together. That says nothing about their values. */
function Question({
  of: one,
  within,
  busy,
  decide,
}: {
  of: ComparedInvoice;
  within: Comparison;
  busy: boolean;
  decide: Decide;
}) {
  const { left, right, candidates } = one;
  if (left && right) {
    const decided = within.decisions.some(
      (said) => said.left === left.position && said.right === right.position,
    );
    if (decided) return null;
    return (
      <Ask
        what="Is this the same invoice in both files?"
        yes="Yes, the same"
        no="No, two invoices"
        busy={busy}
        say={(same) => decide(left.position, right.position, same)}
      />
    );
  }
  const here = left ?? right;
  if (!here || candidates.length === 0) return null;
  const [away, name] = SIDES[left ? 1 : 0];
  return (
    <div className="candidates">
      <p>Which one is it on the {away}?</p>
      <ul>
        {candidates.map((position) => {
          const other = find(within, away, position);
          const same = (yes: boolean) =>
            left ? decide(here.position, position, yes) : decide(position, here.position, yes);
          return (
            <li key={position}>
              <Ask
                what={other ? described(other) : `${name} invoice ${position}`}
                yes="This one"
                no="Not this one"
                busy={busy}
                say={same}
              />
            </li>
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
}: {
  what: string;
  yes: string;
  no: string;
  busy: boolean;
  say: (same: boolean) => void;
}) {
  const id = useId();
  return (
    <div className="ask" role="group" aria-labelledby={id}>
      <p id={id}>{what}</p>
      <div className="answers">
        <button type="button" className="plain" disabled={busy} onClick={() => say(true)}>
          {yes}
        </button>
        <button type="button" className="plain" disabled={busy} onClick={() => say(false)}>
          {no}
        </button>
      </div>
    </div>
  );
}
