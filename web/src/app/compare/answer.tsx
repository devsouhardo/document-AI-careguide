"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type ReactNode, useEffect, useRef, useState } from "react";

import { ApiError, sayWhy, useApi } from "@/lib/api";
import {
  allMatch,
  type ComparedInvoice,
  type Comparison,
  type Decision,
  DOUBTS,
  doubtOf,
  notCompared,
  SIDES,
  sidesToCheck,
} from "@/lib/comparisons";
import { count } from "@/lib/documents";
import { entries } from "@/lib/results";
import { useLoaded } from "@/lib/use-loaded";

import { type Decide, Entry, type Problem, type Spot } from "./entry";
import { compare } from "./pick";

/** Two files compared: what differs first, and what is the same folded away. */
export function Answer({ id }: { id: string }) {
  const api = useApi();
  const path = `/comparisons/${encodeURIComponent(id)}`;
  const { data, problem: notLoaded, status, reload, replace } = useLoaded<Comparison>(path);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  // The invoice of the last decision. It may have moved to another part of the page, and is shown
  // there also when it is far down a long list.
  const [last, setLast] = useState<Spot | null>(null);
  const focus = useRef<{ on: Spot; always: boolean } | null>(null);
  useEffect(() => {
    if (!focus.current) return;
    const { on, always } = focus.current;
    focus.current = null;
    // After a refusal the button may still be there, with the focus on it.
    if (!always && document.activeElement !== document.body) return;
    const heading = document.querySelector<HTMLElement>(`[data-${on.side}="${on.position}"]`);
    // A match is folded away, where nothing can be focused.
    const folded = heading?.closest<HTMLDetailsElement>("details.part");
    if (folded) folded.open = true;
    heading?.focus();
  }, [data]);

  if (notLoaded && !data) {
    // 422 is what an address gets that was cut off or changed.
    const none = status === 404 || status === 422;
    return <p role="alert">{none ? "There is no such comparison." : notLoaded}</p>;
  }
  if (!data) return <p className="quiet">Loading…</p>;

  const decide: Decide = async (from, left, right, same) => {
    if (busy) return;
    setBusy(true);
    setProblem(null);
    try {
      const body = JSON.stringify({ left, right, same });
      const changed = await api<Comparison>(`${path}/decisions`, { method: "PUT", body });
      const on: Spot = { side: "left", position: left };
      focus.current = { on, always: true };
      setLast(on);
      replace(changed);
    } catch (error) {
      setProblem({ from, left, right, text: sayWhy(error) });
      if (error instanceof ApiError && error.status === 409) {
        focus.current = { on: from, always: false };
        setLast(from);
        reload();
      }
    } finally {
      setBusy(false);
    }
  };

  const { invoices, counts, left } = data;
  const having = (...statuses: ComparedInvoice["status"][]) =>
    invoices.filter((one) => statuses.includes(one.status));
  const different = having("different");
  const missing = having("missing_left", "missing_right");
  const unsure = having("unsure");
  const matched = having("matched");
  const skipped = notCompared(invoices);
  const list = (some: ComparedInvoice[], level: "h3" | "h4" = "h3") => (
    <Few must={some.findIndex((one) => last && one[last.side]?.position === last.position)}>
      {some.map((one) => (
        <Entry
          key={`${one.left?.position ?? ""}-${one.right?.position ?? ""}`}
          of={one}
          within={data}
          level={level}
          busy={busy}
          problem={problem}
          decide={decide}
        />
      ))}
    </Few>
  );

  return (
    <>
      <h1>Comparison</h1>
      <dl className="sides">
        {SIDES.map(([side, name]) => (
          <div key={side}>
            <dt>{name}</dt>
            <dd>
              <Link href={`/documents?id=${data[side].document_id}`}>{data[side].filename}</Link>
              <small>{count(counts[side], "invoice")}</small>
            </dd>
          </div>
        ))}
      </dl>
      {data.outdated && <Outdated of={data} why={data.outdated} />}
      <p className="compared">
        {invoices.length === 0
          ? "There are no invoices in either file"
          : `${count(counts.compared, "invoice")} compared`}
      </p>
      {allMatch(data) ? (
        <p className="all-match">
          Everything matches.{" "}
          {counts.compared === 1 ? "The invoice is" : `All ${counts.compared} invoices are`}{" "}
          the same in both files, and every value is confirmed.
        </p>
      ) : (
        <ul className="tally" aria-label="What was found">
          <Tally to="different" number={different.length} what="different" />
          <Tally to="missing" number={missing.length} what="in one file only" />
          <Tally to="unsure" number={unsure.length} what="unsure" />
          <Tally to="matched" number={matched.length} what="the same" />
        </ul>
      )}
      {SIDES.map(
        ([side]) =>
          data[side].unread.length > 0 && (
            <div key={side} className="unread">
              <p>Not read in {data[side].filename}. An invoice may be there that is missing here:</p>
              <ul>
                {data[side].unread.map((one) => (
                  <li key={one}>{one}</li>
                ))}
              </ul>
            </div>
          ),
      )}
      {skipped.length > 0 && (
        <p className="quiet">
          Not compared, because one of the files has no column for it: {skipped.join(", ")}
        </p>
      )}

      <Part id="different" name="Different" some={different}>
        {list(different)}
      </Part>
      <Part id="missing" name="In one file only" some={missing}>
        {list(missing)}
      </Part>
      <Part id="unsure" name="Unsure" some={unsure}>
        <div className="explained">
          <p>
            Unsure means that nobody can tell yet. It isn’t a match, and it isn’t always a mistake.
            Most often a value was read, but nothing confirms that it was read right.
          </p>
          <ToCheck of={data} some={unsure} />
        </div>
        {entries(DOUBTS).map(([doubt, name]) => {
          const some = unsure.filter((one) => doubtOf(one) === doubt);
          return (
            some.length > 0 && (
              <section key={doubt} aria-labelledby={`doubt-${doubt}`}>
                <h3 id={`doubt-${doubt}`}>
                  {name} ({some.length})
                </h3>
                {list(some, "h4")}
              </section>
            )
          );
        })}
      </Part>
      {matched.length > 0 && (
        <details className="part" id="matched">
          <summary>
            <h2>The same ({matched.length})</h2>
          </summary>
          {list(matched)}
        </details>
      )}
      <p>
        <Link href={`/compare?left=${left.document_id}`}>
          Compare {left.filename} with another file
        </Link>
      </p>
    </>
  );
}

function Tally({ to, number, what }: { to: string; number: number; what: string }) {
  const text = (
    <>
      <strong>{number}</strong> {what}
    </>
  );
  return <li>{number > 0 ? <a href={`#${to}`}>{text}</a> : text}</li>;
}

function Part({
  id,
  name,
  some,
  children,
}: {
  id: string;
  name: string;
  some: ComparedInvoice[];
  children: ReactNode;
}) {
  if (some.length === 0) return null;
  return (
    <section className="part" id={id} aria-labelledby={`${id}-name`}>
      <h2 id={`${id}-name`}>
        {name} ({some.length})
      </h2>
      {children}
    </section>
  );
}

/** Confirming values is what turns most unsure ones into an answer. */
function ToCheck({ of, some }: { of: Comparison; some: ComparedInvoice[] }) {
  const sides = sidesToCheck(some);
  if (sides.length === 0) return null;
  return (
    <>
      <p>Check the values first, then compare again:</p>
      <p className="answers">
        {sides.map((side) => (
          <Link key={side} className="button" href={`/review?id=${of[side].document_id}`}>
            Check {of[side].filename}
          </Link>
        ))}
      </p>
    </>
  );
}

function Outdated({ of, why }: { of: Comparison; why: string }) {
  const api = useApi();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const again = async () => {
    setBusy(true);
    setProblem(null);
    try {
      router.replace(await compare(api, of.left.document_id, of.right.document_id));
    } catch (error) {
      setProblem(sayWhy(error));
      setBusy(false);
    }
  };
  return (
    <section className="outdated" aria-label="This comparison is out of date">
      <p>
        {why}. What you see here is how it was before.
        {of.decisions.length > 0 && ` ${startOver(of.decisions)}`}
      </p>
      <button type="button" disabled={busy} onClick={again}>
        {busy ? "Comparing…" : "Compare again"}
      </button>
      {problem && <p role="alert">{problem}</p>}
    </section>
  );
}

function startOver(decisions: Decision[]): string {
  const what = decisions.length === 1 ? "answer" : `${decisions.length} answers`;
  return `Your ${what} about which invoices belong together won’t be in the new comparison.`;
}

const AT_ONCE = 50;

/** A long list is shown in part, so that the page stays quick. All of it when the one at `must`,
 * which is -1 for none, would be hidden. */
function Few({ must, children }: { must: number; children: ReactNode[] }) {
  const [all, setAll] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  const asked = useRef(false);
  // Remembered, so that nothing is hidden again later.
  if (!all && must >= AT_ONCE) setAll(true);
  useEffect(() => {
    // The button that had the focus is gone.
    if (!all || !asked.current) return;
    asked.current = false;
    list.current?.children[AT_ONCE]?.querySelector<HTMLElement>("h3, h4")?.focus();
  }, [all]);
  return (
    <div ref={list}>
      {all ? children : children.slice(0, AT_ONCE)}
      {!all && children.length > AT_ONCE && (
        <button
          type="button"
          className="plain"
          onClick={() => {
            asked.current = true;
            setAll(true);
          }}
        >
          Show all {children.length}
        </button>
      )}
    </div>
  );
}
