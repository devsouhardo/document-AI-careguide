"use client";

import { cn } from "cn";
import { useInView } from "motion/react";
import { useEffect, useRef } from "react";

import type { PageProgress } from "@/lib/documents";
import { empty, type Invoice } from "@/lib/results";
import { usePicture } from "@/lib/use-picture";

import { Dot } from "./dot";
import type { Stop } from "./result";

const STATES = { waiting: "Waiting", reading: "Reading", done: "Finished", failed: "Failed" };

/** Every page of the file, or every invoice of a spreadsheet, to choose one. */
export function Rail({
  documentId,
  stops,
  chosen,
  asking,
  isKnown,
  onChoose,
}: {
  documentId: string;
  stops: Stop[];
  chosen: number;
  asking: Set<Invoice>;
  /** False until the results are there. Then a page can't be said to have no invoice. */
  isKnown: boolean;
  onChoose: (key: number) => void;
}) {
  const hasPages = Boolean(stops[0]?.page);
  const list = useRef<HTMLElement>(null);
  // The chosen one is in sight, also when the address chose it. Only the list moves, never the window.
  useEffect(() => {
    const box = list.current;
    const one = box?.querySelector("[aria-current=true]")?.getBoundingClientRect();
    if (!box || !one) return;
    // On a computer the section scrolls down, on a phone the list in it scrolls sideways.
    for (const frame of [box, box.firstElementChild ?? box]) {
      const { left, right, top, bottom } = frame.getBoundingClientRect();
      if (one.left < left || one.right > right) {
        frame.scrollLeft += (one.left + one.right - left - right) / 2;
      }
      if (one.top < top || one.bottom > bottom) {
        frame.scrollTop += (one.top + one.bottom - top - bottom) / 2;
      }
    }
  }, [chosen]);
  return (
    <section
      ref={list}
      aria-label={hasPages ? "Pages" : "Invoices"}
      className="min-w-0 lg:sticky lg:top-20 lg:max-h-[calc(100dvh-6rem)] lg:overflow-y-auto"
    >
      <ol className="m-0 flex list-none gap-1 p-1 max-lg:overflow-x-auto lg:flex-col">
        {stops.map(({ key, page, found }) => (
          <li key={key} className="max-lg:w-44 max-lg:flex-none">
            <button
              type="button"
              aria-current={key === chosen ? "true" : undefined}
              onClick={() => onChoose(key)}
              className="flex size-full min-h-11 items-center gap-2.5 rounded-lg bg-transparent p-2 text-left text-[0.8125rem] leading-snug font-normal text-foreground hover:bg-card aria-[current=true]:bg-muted"
            >
              {page && <Thumb documentId={documentId} page={page} />}
              <span className="min-w-0">
                <span className="block text-muted-foreground">
                  {page ? "Page" : "Invoice"} {key}
                </span>
                <span
                  className={cn(
                    "line-clamp-2 font-medium wrap-anywhere",
                    (page?.state === "failed" || page?.outcome === "flagged") && "text-destructive",
                  )}
                >
                  {nameOf(page, found, isKnown)}
                </span>
                {found.some(({ invoice }) => asking.has(invoice)) && (
                  <span className="flex items-center gap-1.5 text-muted-foreground">
                    <Dot />
                    To check
                  </span>
                )}
              </span>
            </button>
          </li>
        ))}
      </ol>
    </section>
  );
}

/** Who the invoice is from, or how far the page is. */
function nameOf(page: PageProgress | null, found: Stop["found"], isKnown: boolean): string {
  if (page && page.state !== "done") return STATES[page.state];
  const [first, ...others] = found;
  if (!first) return page?.outcome && isKnown ? "No invoice" : STATES.done;
  if (others.length > 0) return `${found.length} invoices`;
  const { supplier } = first.invoice;
  return supplier.value ?? `Supplier: ${empty(supplier)}`;
}

function Thumb({ documentId, page: { page, state } }: { documentId: string; page: PageProgress }) {
  const frame = useRef<HTMLSpanElement>(null);
  // A file can have a thousand pages, and only those that are looked at are fetched.
  const isSeen = useInView(frame, { once: true, margin: "100px" });
  const { picture, broken } = usePicture(documentId, isSeen && state === "done" ? page : null);
  return (
    <span
      ref={frame}
      aria-hidden="true"
      className="block aspect-[210/297] w-10 flex-none overflow-hidden rounded-xs bg-card shadow-sheet"
    >
      {picture && (
        // The link changes every time, so there is nothing for Next.js to optimize.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={picture.url}
          alt=""
          onError={broken}
          className="size-full bg-white object-cover object-top dark:brightness-90"
        />
      )}
    </span>
  );
}
