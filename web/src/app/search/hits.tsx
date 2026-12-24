"use client";

import { cn } from "cn";
import { FileText, SearchX } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Button, buttonVariants } from "@/components/ui/button";
import { sayWhy, useApi } from "@/lib/api";
import { count } from "@/lib/documents";
import { COLUMNS, empty, FIELDS } from "@/lib/results";
import { addressOf, amountOf, bodyOf, type Found, type Hit } from "@/lib/search";
import { useLoaded } from "@/lib/use-loaded";

import { ToCheck } from "../result/to-check";

const NAMES = { ...FIELDS, ...COLUMNS, filename: "File name" };

/** What one search finds. A new search is a new one of these. */
export function Hits({ query }: { query: string }) {
  const api = useApi();
  const first = useLoaded<Found>("/search", bodyOf(query));
  const [more, setMore] = useState<Found[]>([]);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  if (first.problem) {
    return (
      <p role="alert" className="m-0 text-destructive">
        {first.problem}
      </p>
    );
  }
  const parts = first.data ? [first.data, ...more] : [];
  // A result can move to the next part when something is added in between.
  const hits = [
    ...new Map(parts.flatMap((part) => part.results).map((hit) => [hit.invoice_id, hit])).values(),
  ];
  const next = parts.at(-1)?.next ?? null;

  const load = async () => {
    setBusy(true);
    setProblem(null);
    try {
      const found = await api<Found>("/search", { method: "POST", body: bodyOf(query, next ?? 0) });
      setMore((before) => [...before, found]);
    } catch (error) {
      setProblem(sayWhy(error));
    } finally {
      setBusy(false);
    }
  };

  const found = next === null ? count(hits.length, "invoice") : `The first ${count(hits.length, "invoice")}`;
  return (
    <section aria-label="Results" className="grid gap-3">
      <div className="flex items-baseline justify-between gap-4">
        <h2 className="m-0 text-base font-semibold">Results</h2>
        <p role="status" className="m-0 text-sm text-muted-foreground tabular-nums">
          {first.data ? found : "Searching…"}
        </p>
      </div>
      {first.data && first.data.words_skipped.length > 0 && (
        <p className={NOTE}>
          Too many words for one search. These weren’t looked for: {first.data.words_skipped.join(", ")}.
        </p>
      )}
      {first.data && <About meaning={first.data.meaning} />}
      {!first.data && <Loading />}
      {first.data && hits.length === 0 && <Nothing />}
      {hits.length > 0 && (
        <ul className="m-0 list-none divide-y divide-border overflow-hidden rounded-2xl bg-card p-0 shadow-sheet">
          {hits.map((hit) => (
            <One key={hit.invoice_id} hit={hit} />
          ))}
        </ul>
      )}
      {problem && (
        <p role="alert" className="m-0 text-destructive">
          {problem}
        </p>
      )}
      {next !== null && (
        <Button variant="outline" className="justify-self-center" disabled={busy} onClick={load}>
          Show more
        </Button>
      )}
    </section>
  );
}

const NOTE = "m-0 rounded-xl bg-muted px-4 py-3 text-sm";

function Loading() {
  return (
    <div aria-hidden="true" className="grid gap-px overflow-hidden rounded-2xl shadow-sheet">
      {[0, 1, 2].map((one) => (
        <span key={one} className="h-24 animate-pulse bg-card" style={{ animationDelay: `${one * 120}ms` }} />
      ))}
    </div>
  );
}

function Nothing() {
  return (
    <div className="grid justify-items-center gap-3 rounded-2xl border-2 border-dashed border-foreground/15 px-5 py-12 text-center">
      <SearchX aria-hidden="true" className="size-8 text-muted-foreground" />
      <p className="m-0 max-w-sm text-balance text-muted-foreground">
        No invoice fits. Try fewer or other words, or take a filter away.
      </p>
      <Link href="/" className={buttonVariants({ variant: "outline" })}>
        Start over
      </Link>
    </div>
  );
}

/** What the search couldn't look at. Without this, "nothing found" would say too much. */
function About({ meaning: { state, why, not_ready: waiting } }: Pick<Found, "meaning">) {
  if (state === "unavailable") {
    return (
      <p className={NOTE}>
        These results match the words only. Searching by meaning isn’t available, because {why}.
      </p>
    );
  }
  if (waiting === 0) return null;
  return (
    <p className={NOTE}>
      {count(waiting, "new or changed invoice")} can only be found by {waiting === 1 ? "its" : "their"}{" "}
      words so far.
    </p>
  );
}

function One({ hit }: { hit: Hit }) {
  const { spot } = hit;
  const where = spot.cell
    ? `${spot.sheet ? `sheet “${spot.sheet}”, ` : ""}cell ${spot.cell}`
    : spot.page && `page ${spot.page}`;
  return (
    <li className="group relative grid grid-cols-[minmax(0,1fr)_auto] gap-x-6 gap-y-1 px-4 py-4 wrap-anywhere transition-colors duration-150 hover:bg-muted/60 sm:px-5">
      <h3 className="m-0 text-base font-semibold">
        {/* The whole row can be pressed. */}
        <Link
          href={addressOf(hit)}
          className="text-foreground no-underline outline-none after:absolute after:inset-0 focus-visible:after:rounded-2xl focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ring"
        >
          {hit.supplier.value ?? "Unknown supplier"}
        </Link>
        {hit.supplier.status === "needs_review" && <ToCheck />}
      </h3>
      <dl className="m-0 text-right">
        <dt className="sr-only">Total</dt>
        <dd className="m-0 font-semibold tabular-nums">
          <Total hit={hit} />
        </dd>
      </dl>
      <dl className="col-span-full m-0 flex flex-wrap gap-x-4 gap-y-0.5 text-sm text-muted-foreground tabular-nums">
        {(["invoice_number", "invoice_date", "customer"] as const).map((field) => (
          <div key={field} className="flex gap-1.5">
            {/* A number and a date speak for themselves. Nothing there doesn't. */}
            <dt className={cn(field !== "customer" && hit[field].value !== null && "sr-only")}>
              {NAMES[field]}
            </dt>
            <dd className="m-0 text-foreground">
              <Shown value={hit[field]} />
            </dd>
          </div>
        ))}
      </dl>
      <p className="col-span-full m-0 flex items-start gap-1.5 text-[0.8125rem] text-muted-foreground">
        <FileText aria-hidden="true" className="mt-0.5 size-3.5 flex-none" />
        <span>
          {hit.filename}
          {where && `, ${where}`}
          {!hit.complete && ". Still being read, so this may change"}
        </span>
      </p>
      {hit.matches.length > 0 && (
        <ul
          aria-label="Why it was found"
          className="col-span-full m-0 mt-1 flex list-none flex-wrap gap-1.5 p-0 text-[0.8125rem]"
        >
          {hit.matches.map((match, index) => (
            <li key={index} className={WHY}>
              {match.field === null ? (
                "Similar meaning"
              ) : (
                <>
                  <span className="text-muted-foreground">{NAMES[match.field]}:</span> {match.text}
                  {match.status === "needs_review" && <ToCheck />}
                </>
              )}
            </li>
          ))}
          {hit.words_missing.length > 0 && hit.matches[0]?.by === "words" && (
            <li className={cn(WHY, "text-muted-foreground")}>Without: {hit.words_missing.join(", ")}</li>
          )}
        </ul>
      )}
    </li>
  );
}

const WHY = "rounded-md bg-muted px-2 py-1";

/** The amount and its currency belong together, so one mark after both speaks for either. */
function Total({ hit: { total, currency } }: { hit: Hit }) {
  if (total.value === null) return <Shown value={total} />;
  return (
    <>
      {amountOf(total)} {currency.value ?? <Missing value={currency} what="currency " />}
      {[total, currency].some(({ status }) => status === "needs_review") && <ToCheck />}
    </>
  );
}

/** The value or why there is none, marked when nobody and nothing has confirmed it. */
function Shown({ value }: { value: Hit["total"] }) {
  return (
    <>
      {value.value ?? <Missing value={value} />}
      {value.status === "needs_review" && <ToCheck />}
    </>
  );
}

function Missing({ value: { reason }, what = "" }: { value: Hit["total"]; what?: string }) {
  return (
    <span className="font-normal text-muted-foreground">
      {what}
      {empty({ reason }).toLowerCase()}
    </span>
  );
}
