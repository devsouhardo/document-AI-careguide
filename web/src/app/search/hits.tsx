"use client";

import Link from "next/link";
import { useState } from "react";

import { sayWhy, useApi } from "@/lib/api";
import { count } from "@/lib/documents";
import { COLUMNS, empty, FIELDS } from "@/lib/results";
import { addressOf, amountOf, bodyOf, type Found, type Hit } from "@/lib/search";
import { useLoaded } from "@/lib/use-loaded";

const NAMES = { ...FIELDS, ...COLUMNS, filename: "File name" };

/** What one search finds. A new search is a new one of these. */
export function Hits({ query }: { query: string }) {
  const api = useApi();
  const first = useLoaded<Found>("/search", bodyOf(query));
  const [more, setMore] = useState<Found[]>([]);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  if (first.problem) return <p role="alert">{first.problem}</p>;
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

  return (
    <section aria-label="Results">
      <p role="status" className="quiet">
        {first.data
          ? next === null
            ? count(hits.length, "invoice")
            : `The first ${count(hits.length, "invoice")}`
          : "Searching…"}
      </p>
      {first.data && first.data.words_skipped.length > 0 && (
        <p className="notice">
          Too many words for one search. These weren’t looked for: {first.data.words_skipped.join(", ")}.
        </p>
      )}
      {first.data && <About meaning={first.data.meaning} />}
      <ul className="hits">
        {hits.map((hit) => (
          <One key={hit.invoice_id} hit={hit} />
        ))}
      </ul>
      {problem && <p role="alert">{problem}</p>}
      {next !== null && (
        <button type="button" className="plain" disabled={busy} onClick={load}>
          Show more
        </button>
      )}
    </section>
  );
}

/** What the search couldn't look at. Without this, "nothing found" would say too much. */
function About({ meaning: { state, why, not_ready: waiting } }: Pick<Found, "meaning">) {
  if (state === "unavailable") {
    return (
      <p className="notice">
        These results match the words only. Searching by meaning isn’t available, because {why}.
      </p>
    );
  }
  if (waiting === 0) return null;
  return (
    <p className="notice">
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
    <li>
      <h2>
        <Link href={addressOf(hit)}>{hit.supplier.value ?? "Unknown supplier"}</Link>
        {hit.supplier.status === "needs_review" && <ToCheck />}
      </h2>
      <p className="quiet">
        {hit.filename}
        {where && `, ${where}`}
        {!hit.complete && ". Still being read, so this may change"}
      </p>
      <dl>
        {(["invoice_number", "invoice_date", "customer", "total"] as const).map((field) => (
          <div key={field}>
            <dt>{NAMES[field]}</dt>
            <dd>
              {field === "total" ? <Total hit={hit} /> : <Shown value={hit[field]} />}
            </dd>
          </div>
        ))}
      </dl>
      {hit.matches.length > 0 && (
        <ul className="why" aria-label="Why it was found">
          {hit.matches.map((match, index) => (
            <li key={index}>
              {match.field === null ? (
                "Similar meaning"
              ) : (
                <>
                  {NAMES[match.field]}: {match.text}
                  {match.status === "needs_review" && <ToCheck />}
                </>
              )}
            </li>
          ))}
          {hit.words_missing.length > 0 && hit.matches[0]?.by === "words" && (
            <li>Without: {hit.words_missing.join(", ")}</li>
          )}
        </ul>
      )}
    </li>
  );
}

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
    <span className="quiet">
      {what}
      {empty({ reason }).toLowerCase()}
    </span>
  );
}

function ToCheck() {
  return (
    <>
      {" "}
      <small className="to-check">To check</small>
    </>
  );
}
