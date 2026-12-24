"use client";

import { cn } from "cn";
import {
  ArrowLeftRight,
  ChevronDown,
  CircleAlert,
  CircleCheck,
  CircleHelp,
  CircleMinus,
  FileText,
  History,
  Replace,
  Sheet,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Fragment, type ReactNode, useEffect, useRef, useState } from "react";

import { Button, buttonVariants } from "@/components/ui/button";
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
    const folded = heading?.closest<HTMLDetailsElement>("details[data-part]");
    if (folded) folded.open = true;
    heading?.focus();
  }, [data]);

  if (notLoaded && !data) {
    // 422 is what an address gets that was cut off or changed.
    const none = status === 404 || status === 422;
    return <p role="alert">{none ? "There is no such comparison." : notLoaded}</p>;
  }
  if (!data) return <p className="m-0 text-muted-foreground">Loading…</p>;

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

  // Two files that share nothing were most likely never meant to be the same.
  const isStrange = counts.compared === 0 && counts.left > 0 && counts.right > 0;
  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="m-0 text-3xl tracking-tighter sm:text-4xl">Comparison</h1>
        <Link href={`/compare?left=${left.document_id}`} className={buttonVariants({ variant: "outline" })}>
          <Replace aria-hidden="true" className="size-4" />
          Choose other files
        </Link>
      </div>
      {data.outdated && <Outdated of={data} why={data.outdated} />}
      <div className="grid gap-5 rounded-2xl bg-card p-4 shadow-sheet sm:p-5">
        <div className="grid items-center gap-3 sm:grid-cols-[1fr_auto_1fr]">
          {SIDES.map(([side, name]) => (
            <Fragment key={side}>
              {side === "right" && (
                <ArrowLeftRight
                  aria-hidden="true"
                  className="size-5 text-muted-foreground max-sm:hidden"
                />
              )}
              <div className="flex min-w-0 items-center gap-3">
                <span
                  aria-hidden="true"
                  className="grid size-10 flex-none place-items-center rounded-lg bg-muted"
                >
                  {/\.(xlsx?|csv)$/i.test(data[side].filename) ? <Sheet /> : <FileText />}
                </span>
                <div className="min-w-0">
                  <p className="m-0 text-xs text-muted-foreground">
                    {name}, {count(counts[side], "invoice")}
                  </p>
                  <p className="m-0 truncate font-medium">
                    <Link
                      href={`/documents?id=${data[side].document_id}`}
                      title={data[side].filename}
                      className="decoration-foreground/30 underline-offset-3 hover:decoration-foreground"
                    >
                      {data[side].filename}
                    </Link>
                  </p>
                </div>
              </div>
            </Fragment>
          ))}
        </div>
        <div className="border-t border-border pt-4">
          <p className="m-0 text-xl font-semibold tracking-tight">
            {invoices.length === 0
              ? "There are no invoices in either file"
              : `${count(counts.compared, "invoice")} compared`}
          </p>
          {isStrange && (
            <p className="mt-1 mb-0 max-w-2xl text-[0.9375rem] text-muted-foreground">
              No invoice is in both files. Comparing helps when two files should hold the same
              invoices, such as what a supplier sent and your own list.
            </p>
          )}
          {allMatch(data) ? (
            <p className="mt-2 mb-0 flex items-start gap-2 text-success">
              <CircleCheck aria-hidden="true" className="mt-0.5 size-5 flex-none" />
              <span>
                Everything matches.{" "}
                {counts.compared === 1 ? "The invoice is" : `All ${counts.compared} invoices are`}{" "}
                the same in both files, and every value is confirmed.
              </span>
            </p>
          ) : (
            invoices.length > 0 && (
              <ul
                aria-label="What was found"
                className="m-0 mt-4 grid list-none grid-cols-2 gap-2 p-0 sm:grid-cols-4"
              >
                <Tally to="different" number={different.length} what="different" />
                <Tally to="missing" number={missing.length} what="in one file only" />
                <Tally to="unsure" number={unsure.length} what="unsure" />
                <Tally to="matched" number={matched.length} what="the same" />
              </ul>
            )
          )}
        </div>
      </div>
      {SIDES.map(
        ([side]) =>
          data[side].unread.length > 0 && (
            <div key={side} className={NOTE}>
              <p className="m-0 flex items-start gap-2 font-medium">
                <CircleAlert aria-hidden="true" className="mt-0.5 size-4.5 flex-none text-destructive" />
                <span>
                  Not read in {data[side].filename}. An invoice may be there that is missing here:
                </span>
              </p>
              <ul className="mt-1 mb-0 pl-11">
                {data[side].unread.map((one) => (
                  <li key={one}>{one}</li>
                ))}
              </ul>
            </div>
          ),
      )}
      {skipped.length > 0 && (
        <p className="m-0 text-sm text-muted-foreground">
          Not compared, because one of the files has no column for it: {skipped.join(", ")}
        </p>
      )}

      <Part
        id="different"
        name="Different"
        what="Both values are confirmed, and they aren’t the same."
        some={different}
      >
        {list(different)}
      </Part>
      <Part
        id="missing"
        name="In one file only"
        what="The other file was read completely, and doesn’t have these."
        some={missing}
      >
        {SIDES.map(([side]) => {
          const some = missing.filter((one) => one[side]);
          return (
            some.length > 0 && (
              <section key={side} aria-labelledby={`only-${side}`}>
                <h3 id={`only-${side}`} className={GROUP}>
                  Only in {data[side].filename} ({some.length})
                </h3>
                {list(some, "h4")}
              </section>
            )
          );
        })}
      </Part>
      <Part
        id="unsure"
        name="Unsure"
        what="Nobody can tell yet. Most often a value was read, but nothing confirms that it was read right."
        some={unsure}
      >
        <ToCheck of={data} some={unsure} />
        {entries(DOUBTS).map(([doubt, name]) => {
          const some = unsure.filter((one) => doubtOf(one) === doubt);
          return (
            some.length > 0 && (
              <section key={doubt} aria-labelledby={`doubt-${doubt}`}>
                <h3 id={`doubt-${doubt}`} className={GROUP}>
                  {name} ({some.length})
                </h3>
                {list(some, "h4")}
              </section>
            )
          );
        })}
      </Part>
      {matched.length > 0 && (
        <details data-part id="matched" className="group/part scroll-mt-20">
          <summary className="flex w-fit cursor-pointer list-none items-center gap-2 rounded-lg [&::-webkit-details-marker]:hidden">
            <ChevronDown
              aria-hidden="true"
              className="size-5 text-muted-foreground transition-transform duration-150 not-group-open/part:-rotate-90"
            />
            <h2 className="m-0 text-lg font-semibold">The same ({matched.length})</h2>
          </summary>
          <div className="mt-3">{list(matched)}</div>
        </details>
      )}
    </div>
  );
}

const NOTE = "rounded-xl border border-border bg-card px-4 py-3 text-sm wrap-anywhere";
const GROUP = "mt-0 mb-2 text-sm font-medium wrap-anywhere text-muted-foreground";

const SIGNS = {
  different: <CircleAlert className="text-attention" />,
  missing: <CircleMinus className="text-attention" />,
  unsure: <CircleHelp className="text-muted-foreground" />,
  matched: <CircleCheck className="text-success" />,
};

function Tally({ to, number, what }: { to: keyof typeof SIGNS; number: number; what: string }) {
  const text = (
    <>
      <span aria-hidden="true" className={cn("[&_svg]:size-4.5", number === 0 && "opacity-40 grayscale")}>
        {SIGNS[to]}
      </span>
      <span>
        <strong className="block text-xl leading-tight font-semibold tabular-nums">{number}</strong>{" "}
        <span className="text-[0.8125rem] text-muted-foreground">{what}</span>
      </span>
    </>
  );
  const look = "flex h-full items-start gap-2.5 rounded-xl p-3";
  return (
    <li>
      {number > 0 ? (
        <a
          href={`#${to}`}
          onClick={() => {
            // What is the same is folded away.
            const part = document.getElementById(to);
            if (part instanceof HTMLDetailsElement) part.open = true;
          }}
          className={cn(look, "bg-muted text-foreground no-underline transition-colors duration-150 hover:bg-foreground/12")}
        >
          {text}
        </a>
      ) : (
        <span className={cn(look, "text-muted-foreground")}>{text}</span>
      )}
    </li>
  );
}

function Part({
  id,
  name,
  what,
  some,
  children,
}: {
  id: keyof typeof SIGNS;
  name: string;
  /** What it means to be here. */
  what: string;
  some: ComparedInvoice[];
  children: ReactNode;
}) {
  if (some.length === 0) return null;
  return (
    <section id={id} aria-labelledby={`${id}-name`} className="grid scroll-mt-20 gap-4">
      <div>
        <h2 id={`${id}-name`} className="m-0 text-lg font-semibold">
          {name} ({some.length})
        </h2>
        <p className="m-0 text-sm text-muted-foreground">{what}</p>
      </div>
      {children}
    </section>
  );
}

/** Confirming values is what turns most unsure ones into an answer. */
function ToCheck({ of, some }: { of: Comparison; some: ComparedInvoice[] }) {
  const sides = sidesToCheck(some);
  if (sides.length === 0) return null;
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-xl bg-muted px-4 py-3 text-sm">
      <p className="m-0 min-w-0 flex-1 basis-60">Check the values first, then compare again.</p>
      <div className="flex min-w-0 flex-wrap gap-2">
        {sides.map((side) => (
          <Link
            key={side}
            className={buttonVariants({ size: "sm", className: "max-w-full shrink" })}
            href={`/review?id=${of[side].document_id}`}>
            <span className="truncate">Check {of[side].filename}</span>
          </Link>
        ))}
      </div>
    </div>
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
    <section
      aria-label="This comparison is out of date"
      className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-xl bg-muted px-4 py-3"
    >
      <History aria-hidden="true" className="size-5 flex-none text-attention" />
      <p className="m-0 min-w-0 flex-1 basis-60 text-[0.9375rem]">
        {why}. What you see here is how it was before.
        {of.decisions.length > 0 && ` ${startOver(of.decisions)}`}
      </p>
      <Button disabled={busy} onClick={again}>
        {busy ? "Comparing…" : "Compare again"}
      </Button>
      {problem && (
        <p role="alert" className="m-0 w-full text-sm text-destructive">
          {problem}
        </p>
      )}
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
    <div
      ref={list}
      className="divide-y divide-border overflow-hidden rounded-xl shadow-sheet"
    >
      {all ? children : children.slice(0, AT_ONCE)}
      {!all && children.length > AT_ONCE && (
        <Button
          variant="ghost"
          className="w-full rounded-none bg-card"
          onClick={() => {
            asked.current = true;
            setAll(true);
          }}
        >
          Show all {children.length}
        </Button>
      )}
    </div>
  );
}
