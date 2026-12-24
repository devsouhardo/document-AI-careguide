"use client";

import { useState } from "react";

import { type DocumentStatus, isBeingRead, type PageProgress, tries } from "@/lib/documents";
import type { Invoice, Place, Results, Value } from "@/lib/results";
import { RECONNECTING } from "@/lib/use-polled";

import { itemsOf } from "../review/questions";
import { Spot } from "../spot";
import { InvoiceView, type Marking } from "./invoice-view";
import { Paper } from "./paper";
import { Rail } from "./rail";
import { usePageChoice } from "./use-page-choice";
import type { useResults } from "./use-results";

/** An invoice with its place among all of the file. */
export interface Numbered {
  invoice: Invoice;
  index: number;
}

/** One entry on the left: a page with what is on it, or an invoice of a spreadsheet. */
export interface Stop {
  key: number;
  page: PageProgress | null;
  found: Numbered[];
}

/** What was read from one file so far, beside the page it was read from. */
export function Result({
  file,
  results,
}: {
  file: DocumentStatus;
  results: ReturnType<typeof useResults>;
}) {
  const { data, problem, reconnecting, reload } = results;
  const choice = usePageChoice(file.id, reload);
  const [key, setKey] = useState(1);
  // What a person pressed stays marked, and what they point at is marked for as long as they do.
  const [picked, setPicked] = useState<Value | null>(null);
  const [pointed, setPointed] = useState<Value | null>(null);

  const invoices = data?.invoices ?? [];
  const asking = asked(data);
  const stops = stopsOf(file, invoices);
  const stop = stops.find((one) => one.key === key) ?? stops[0];
  const waiting = problem ? (
    <p role="alert" className="m-0">
      {problem}
    </p>
  ) : !data ? (
    <p className="m-0 text-muted-foreground">{reconnecting ? RECONNECTING : "Loading…"}</p>
  ) : null;
  if (!stop) {
    return waiting ?? (data?.complete ? <p className="m-0">No invoices found in this file.</p> : null);
  }

  const { page, found } = stop;
  const marked = [pointed, picked, found[0]?.invoice.total].find(
    (value) => value && isHere(value.place, page),
  );
  const marking: Marking = {
    marked: marked ?? null,
    onPoint: setPointed,
    onPick: (value) => {
      setPicked(value);
      if (value.place?.kind === "page" && page) setKey(value.place.page);
    },
  };
  const place = marked?.place ?? null;
  return (
    <div
      data-rail={stops.length > 1}
      className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] lg:items-start lg:gap-6 lg:data-[rail=true]:grid-cols-[12rem_minmax(0,1fr)_minmax(0,1.1fr)]"
    >
      {stops.length > 1 && (
        <Rail
          documentId={file.id}
          stops={stops}
          chosen={stop.key}
          asking={asking}
          isKnown={data !== null}
          onChoose={(next) => {
            setKey(next);
            setPicked(null);
            setPointed(null);
          }}
        />
      )}
      {page ? (
        <Paper
          key={page.page}
          documentId={file.id}
          page={page}
          box={place?.kind === "page" ? place.box : null}
          isPicked={picked !== null && marked === picked}
        />
      ) : (
        <div className="min-w-0 lg:sticky lg:top-20">
          {found[0] && marked && (
            <Spot
              documentId={file.id}
              of={{ key: "", place, pages: [], invoice: found[0].invoice, value: marked }}
            />
          )}
        </div>
      )}
      <div className="grid min-w-0 gap-8">
        {waiting}
        {choice.problem && (
          <p role="alert" className="m-0">
            {choice.problem}
          </p>
        )}
        {found.map(({ index }) => (
          <InvoiceView
            key={index}
            invoices={invoices}
            index={index}
            asking={!isBeingRead(file)}
            marking={marking}
            busy={choice.busy || !data?.complete}
            onChoose={choice.choose}
          />
        ))}
        {page && !waiting && found.length === 0 && <NoInvoice page={page} />}
      </div>
    </div>
  );
}

/** Why a page has nothing to show, so that none is left out silently. */
function NoInvoice({ page: { page, state, outcome, detail, attempts } }: { page: PageProgress }) {
  if (state === "waiting") return <p className="m-0 text-muted-foreground">This page is waiting to be read.</p>;
  if (state === "reading") return <p className="m-0 text-muted-foreground">This page is being read.</p>;
  if (state === "failed") {
    return (
      <p className="m-0 text-destructive">
        Page {page}: {detail ?? "This page couldn’t be read"}
        {tries(attempts)}
      </p>
    );
  }
  return (
    <p className={outcome === "flagged" ? "m-0 text-destructive" : "m-0"}>
      Page {page}: {detail ?? "There is no invoice on this page"}
    </p>
  );
}

/** Every page with the invoices on it. A spreadsheet has no pages, so there each invoice counts. */
function stopsOf({ pages, page_count: size }: DocumentStatus, invoices: Invoice[]): Stop[] {
  const all = invoices.map((invoice, index) => ({ invoice, index }));
  if (pages.length === 0 || size === null) {
    return all.map((one) => ({ key: one.index + 1, page: null, found: [one] }));
  }
  const on = new Map<number, Numbered[]>();
  for (const one of all) {
    for (const page of one.invoice.pages) on.set(page, [...(on.get(page) ?? []), one]);
  }
  return pages.map((page) => ({ key: page.page, page, found: on.get(page.page) ?? [] }));
}

/** The invoices with something that waits for a person. */
function asked(data: Results | null): Set<Invoice> {
  const open = data ? itemsOf(data).filter((item) => item.open) : [];
  return new Set(open.flatMap(({ invoice }) => invoice ?? []));
}

/** Whether a value can be marked on what is shown now. */
function isHere(place: Place | null | undefined, page: PageProgress | null): boolean {
  if (place?.kind === "cell") return page === null;
  return Boolean(place?.box) && place?.page === page?.page;
}
