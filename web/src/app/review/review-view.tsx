"use client";

import { ChevronLeft } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { buttonVariants } from "@/components/ui/button";
import { ApiError, sayWhy, useApi } from "@/lib/api";
import {
  count,
  describe,
  type DocumentStatus,
  isBeingRead,
  LOOK_AGAIN_MS,
  nextLook,
  noSuchFile,
  QUESTIONS_WAIT,
} from "@/lib/documents";
import type { Invoice, Suggestion } from "@/lib/results";
import { RECONNECTING, usePolled } from "@/lib/use-polled";

import { useResults, withChanges } from "../result/use-results";
import { Spot } from "../spot";
import { Question } from "./question";
import { type Item, itemsOf, nextOpen, sameValue, whereAll } from "./questions";

const newsIn = (data: DocumentStatus) => nextLook([data]);

export function ReviewView() {
  const params = useSearchParams();
  const id = params.get("id");
  if (!id) return <p role="alert">This address names no file.</p>;
  const [invoice, field] = [params.get("invoice"), params.get("field")];
  const line = Number(params.get("line")) || undefined;
  const isStart = (item: Item) =>
    item.invoice?.id === invoice && item.field === field && item.line === line;
  return <Review key={`${params}`} id={id} isStart={isStart} />;
}

/** `isStart` finds the value that the address names, such as one that was searched for. */
interface Start {
  isStart: (item: Item) => boolean;
}

function Review({ id, isStart }: { id: string } & Start) {
  const file = usePolled<DocumentStatus>(`/documents/${encodeURIComponent(id)}/status`, newsIn);
  if (file.problem) return <p role="alert">{noSuchFile(file.problem)}</p>;
  if (!file.data) {
    return (
      <p role="status" className="quiet">
        {file.reconnecting ? RECONNECTING : "Loading…"}
      </p>
    );
  }
  return (
    <Questions
      file={file.data}
      reconnecting={file.reconnecting}
      reload={file.reload}
      isStart={isStart}
    />
  );
}

function Questions({
  file,
  reconnecting,
  reload,
  isStart,
}: { file: DocumentStatus; reconnecting: boolean; reload: () => void } & Start) {
  const api = useApi();
  const done = file.pages.filter((page) => page.state === "done").length;
  const results = useResults(file.id, `${file.status} ${done}`);
  const items = useMemo(() => (results.data ? itemsOf(results.data) : []), [results.data]);
  const [chosen, setChosen] = useState<string | null>(null);
  const [started, setStarted] = useState(false);
  const [skipped, setSkipped] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  // What the last answer did, when that can't be seen: it settled several invoices, or none.
  const [covered, setCovered] = useState<string | null>(null);

  // The results decide, not `file`: they say what the values below belong to.
  const waits = results.data !== null && isBeingRead(results.data);
  const [waited, setWaited] = useState(false);
  if (waits !== waited) {
    setWaited(waits);
    // Someone began to read the file again, so the question on the screen isn't asked any more.
    if (waits) setChosen(null);
  }

  // Nobody looks at a finished file again and again. So when the results say that it is being read
  // after all, this finds out how far it is.
  const behind = waits && !isBeingRead(file);
  const again = results.reload;
  useEffect(() => {
    if (!behind) return;
    const timer = setTimeout(() => {
      reload();
      again();
    }, LOOK_AGAIN_MS);
    return () => clearTimeout(timer);
  }, [behind, results.data, reload, again]);

  // A half-typed fix stays with its value when the file is put together again, and is dropped when
  // that value can't be told for certain. `as` is new for every other value.
  const [shown, setShown] = useState<{ item: Item; as: number } | null>(null);
  const wanted = waits && !waited ? null : chosen;
  const kept = shown && shown.item.key === wanted ? sameValue(items, shown.item) : null;

  // Without a choice, or when the chosen one is gone, the first open question.
  const item =
    kept ??
    items.find((one) => (wanted === null ? !started && isStart(one) : one.key === wanted)) ??
    nextOpen(items, null, skipped);
  if (item && !started) setStarted(true);
  const open = items.filter((one) => one.open && !one.askedIn).length;
  // The most that was open since this page was opened. The line at the top fills up from there.
  const [most, setMost] = useState(0);
  if (open > most) setMost(open);
  // Remembered, so that the question stays when another one before it opens.
  if (item && item.key !== wanted) setChosen(item.key);
  if (item !== (shown?.item ?? null)) {
    const before = shown?.as ?? 0;
    setShown(item && { item, as: kept ? before : before + 1 });
  }

  if (results.problem) return <p role="alert">{results.problem}</p>;
  if (!results.data) {
    return <p className="quiet">{results.reconnecting ? RECONNECTING : "Loading…"}</p>;
  }

  const go = (from: Item[], after: string, skip: Set<string>) => {
    setProblem(null);
    // Someone who fixed one value of a joint question goes back to the rest of it.
    const joint = items.find((one) => one.key === after)?.askedIn;
    const back = from.find((one) => one.key === joint && one.open && !skip.has(one.key));
    setChosen((back ?? nextOpen(from, after, skip))?.key ?? null);
  };
  const answer = async (of: Item, body: object) => {
    setBusy(true);
    setCovered(null);
    try {
      if (of.lost) {
        await api(`/corrections/${of.lost.id}`, { method: "DELETE" });
        go(
          items.filter((one) => one !== of),
          of.key,
          skipped,
        );
        return results.reload();
      }
      const { invoice, field, line = null, together } = of;
      if (!invoice) return;
      const { id, revision } = invoice;
      const sameName = together?.[0]?.field === "supplier";
      // Always exactly the ones that were shown.
      const changed = sameName
        ? await api<Invoice[]>(`/documents/${file.id}/accept-supplier`, {
            method: "POST",
            body: JSON.stringify({
              invoices: together.map((one) => ({
                id: one.invoice?.id,
                revision: one.invoice?.revision,
              })),
            }),
          })
        : [
            together
              ? await api<Invoice>(`/invoices/${id}/accept`, {
                  method: "POST",
                  body: JSON.stringify({
                    revision,
                    values: together.map((one) => ({ line: one.line, field: one.field })),
                  }),
                })
              : await api<Invoice>(`/invoices/${id}`, {
                  method: "PATCH",
                  body: JSON.stringify({ revision, field, line, ...body }),
                }),
          ];
      if (sameName) setCovered(`${whereAll(together)}: “${of.shown}” is settled`);
      results.replace(changed);
      // Another answer about this supplier opens the invoices that the old one settled.
      if (field === "supplier" && of.value?.decision) results.reload();
      // A correction can settle other questions about the same invoice, or open new ones.
      const invoices = results.data && withChanges(results.data.invoices, changed);
      go(results.data && invoices ? itemsOf({ ...results.data, invoices }) : [], of.key, skipped);
    } catch (error) {
      const moved = error instanceof ApiError && (error.status === 404 || error.status === 409);
      if (moved) results.reload();
      setProblem(moved ? "This invoice was changed in the meantime. Look at it again" : sayWhy(error));
    } finally {
      setBusy(false);
      // Someone else may have had the file read again, and the old values still take answers.
      reload();
    }
  };
  const dismiss = async ({ invoice }: Item, { id }: Suggestion) => {
    setBusy(true);
    setProblem(null);
    setCovered(null);
    try {
      await api(`/suggestions/${id}`, { method: "DELETE" });
      const left = invoice?.suggestions?.filter((one) => one.id !== id);
      if (invoice) results.replace([{ ...invoice, suggestions: left }]);
      setCovered("The suggestion is dismissed. The value still waits for your answer");
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) results.reload();
      setProblem(sayWhy(error));
    } finally {
      setBusy(false);
    }
  };
  const skip = (of: Item) => {
    const more = of.open ? new Set(skipped).add(of.key) : skipped;
    setSkipped(more);
    go(items, of.key, more);
  };

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2">
        <Link
          href={`/documents?id=${file.id}`}
          className={buttonVariants({ variant: "outline", className: "pl-2.5" })}
        >
          <ChevronLeft aria-hidden="true" className="size-4" />
          Back to the file
        </Link>
        <h1 className="m-0 min-w-0 flex-1 truncate text-base font-semibold" title={file.filename}>
          {file.filename}
        </h1>
        <span role="status" className="text-sm text-muted-foreground tabular-nums max-sm:basis-full">
          {[
            open > 0 ? `${count(open, "question")} left` : !waits && "Nothing left to check",
            waits && (file.paused_until ? describe(file) : "The file is still being read"),
            (reconnecting || results.reconnecting) && RECONNECTING,
          ]
            .filter(Boolean)
            .join(". ")}
        </span>
      </div>
      <div aria-hidden="true" className="how-far">
        <div style={{ transform: `scaleX(${most > 0 ? 1 - open / most : 0})` }} />
      </div>
      <p className="covered" aria-live="polite">
        {covered}
      </p>
      {item ? (
        <div className="review">
          <Question
            key={shown?.as}
            item={item}
            documentId={file.id}
            busy={busy}
            problem={problem}
            accept={() => answer(item, { action: "accept" })}
            fix={(value) => answer(item, { action: "change", value })}
            skip={() => skip(item)}
            choose={(one) => {
              setProblem(null);
              setChosen(one.key);
            }}
            take={({ id, value }) => answer(item, { action: "change", value, suggestion: id })}
            dismiss={(one) => dismiss(item, one)}
          />
          <Spot of={item} documentId={file.id} />
        </div>
      ) : (
        <End
          file={file}
          skipped={open}
          waits={waits}
          again={() => {
            setSkipped(new Set());
            go(items, "", new Set());
          }}
        />
      )}
      <Everything items={items} current={item} onChoose={setChosen} />
    </>
  );
}

function End({
  file,
  skipped,
  waits,
  again,
}: {
  file: DocumentStatus;
  skipped: number;
  waits: boolean;
  again: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  return (
    <section className="end">
      <h2 ref={heading} tabIndex={-1}>
        {skipped > 0
          ? `You skipped ${count(skipped, "question")}`
          : waits
            ? QUESTIONS_WAIT
            : "Everything is checked"}
      </h2>
      {waits && (
        <p>
          {skipped > 0
            ? `More ${QUESTIONS_WAIT.toLowerCase()}.`
            : "Until then, other pages can still settle a value. This page begins by itself."}
        </p>
      )}
      <p>
        {skipped > 0 && (
          <button type="button" onClick={again}>
            Look at {skipped === 1 ? "it" : "them"} now
          </button>
        )}{" "}
        <Link className="button" href={`/documents?id=${file.id}`}>
          Back to the file
        </Link>
      </p>
    </section>
  );
}

function stateOf({ open, settled, value, note, suggestions }: Item): string {
  if (open) return suggestions?.length ? "To check, with a suggestion" : "To check";
  if (!settled) return "Not confirmed yet";
  return (value?.decision?.because_of && note) || "Confirmed";
}

/** Every value, also the confirmed ones, for whoever wants to look or fix one of them. */
function Everything({
  items,
  current,
  onChoose,
}: {
  items: Item[];
  current: Item | null;
  onChoose: (key: string) => void;
}) {
  return (
    <details className="everything">
      <summary>All values</summary>
      <ul>
        {items.map((item) => (
          <li key={item.key}>
            <button
              type="button"
              aria-current={item.key === current?.key}
              onClick={(event) => {
                // Lets go of the focus, so that the chosen question takes it.
                if (item.key !== current?.key) event.currentTarget.blur();
                onChoose(item.key);
              }}
            >
              <span>{[item.where, item.name].filter(Boolean).join(", ")}</span>
              <strong>{item.shown}</strong>
              <small>{stateOf(item)}</small>
            </button>
          </li>
        ))}
      </ul>
    </details>
  );
}
