"use client";

import { cn } from "cn";
import { Check, ChevronRight } from "lucide-react";
import { motion } from "motion/react";
import Link from "next/link";
import { type Ref, useId } from "react";

import { buttonVariants } from "@/components/ui/button";
import { count, day, describe, shareRead, type StoredDocument, timeLeft } from "@/lib/documents";

import { Dot } from "../result/dot";

/** The columns of the list. On a phone, what isn't the name or the next step goes below the name. */
const COLUMNS =
  "grid grid-cols-[minmax(0,1fr)_auto_1rem] items-center gap-x-3 md:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1fr)_12rem_1rem] md:gap-x-5";

/** What a file looks like in the list, also while it is on its way. */
export const ROW = `${COLUMNS} relative min-h-17 list-none gap-y-1 border-b border-border px-2 py-3 sm:px-4`;

/** What goes on with a file takes the place of what is known about it. */
export const BUSY =
  "text-[0.8125rem] text-muted-foreground tabular-nums max-md:col-start-1 max-md:row-start-2 md:col-span-2 md:max-w-md";

/** The next step with a file, at the end of its row. */
export const LAST = "max-md:col-start-2 max-md:row-span-2 max-md:row-start-1 md:col-start-4 justify-self-end";

/** How a file arrives, leaves, and makes room for another. */
export const MOVES = {
  layout: "position",
  initial: { opacity: 0, y: -8 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, transition: { duration: 0.12 } },
} as const;

/** What the columns are. Every row says it for itself where that isn't seen. */
export function Columns() {
  return (
    <div
      aria-hidden="true"
      className={cn(COLUMNS, "border-b border-border px-4 pb-2 text-[0.8125rem] text-muted-foreground max-md:hidden")}
    >
      <span>Name</span>
      <span>Invoices</span>
      <span>Kept until</span>
    </div>
  );
}

/** One file: what is in it, how far it is, and the one thing to do with it. */
export function FileRow({ document, ref }: { document: StoredDocument; ref?: Ref<HTMLLIElement> }) {
  const { id, filename, status, error, paused_until: paused, invoices, to_review: left } = document;
  const name = useId();
  const isReading = status === "processing" && !paused;
  // A sentence of its own. Everything else is said by the columns.
  const note = error || paused || status === "failed" ? describe(document) : null;
  return (
    <motion.li
      ref={ref}
      {...MOVES}
      className={cn(ROW, "group transition-colors duration-150 ease-out hover:bg-card")}
    >
      <div className="min-w-0">
        {/* The whole row can be pressed. */}
        <Link
          id={name}
          className="line-clamp-2 font-medium wrap-anywhere text-foreground no-underline outline-none after:absolute after:inset-0 focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ring"
          href={`/documents?id=${id}`}
          title={filename}
        >
          {filename}
        </Link>
        {note && (
          <span
            className={cn(
              "block text-[0.8125rem] leading-snug wrap-anywhere",
              paused ? "text-muted-foreground" : "text-destructive",
            )}
          >
            {note}
          </span>
        )}
      </div>
      {isReading ? (
        <BeingRead document={document} />
      ) : (
        <>
          <span className="text-muted-foreground tabular-nums max-md:col-start-1 max-md:row-start-2 max-md:text-[0.8125rem]">
            {typeof invoices === "number" && (
              <>
                {invoices}{" "}
                <span className="md:sr-only">{invoices === 1 ? "invoice" : "invoices"}</span>
              </>
            )}
          </span>
          <span className="text-muted-foreground max-md:hidden md:col-start-3">
            <span className="sr-only">Kept until </span>
            {day(document.kept_until)}
          </span>
        </>
      )}
      {left > 0 ? (
        <Link
          href={`/review?id=${id}`}
          aria-describedby={name}
          className={buttonVariants({ variant: "outline", className: `${LAST} z-10 gap-2` })}
        >
          <Dot />
          <span>
            <span className="max-sm:sr-only">Answer</span> {count(left, "question")}
          </span>
        </Link>
      ) : (
        status === "done" &&
        !error && (
          <span className={cn(LAST, "flex items-center gap-1.5 text-[0.9375rem] text-muted-foreground")}>
            <Check aria-hidden="true" className="size-4 flex-none text-success" />
            Checked
          </span>
        )
      )}
      <ChevronRight
        aria-hidden="true"
        className="size-4 text-muted-foreground transition-transform duration-150 ease-out group-hover:translate-x-0.5 max-md:col-start-3 max-md:row-span-2 max-md:row-start-1 md:col-start-5"
      />
    </motion.li>
  );
}

function BeingRead({ document }: { document: StoredDocument }) {
  const { reading, page_count: pages } = document;
  const share = shareRead(document);
  const time = timeLeft(reading?.seconds_left);
  return (
    <div className={BUSY}>
      <span className="flex flex-wrap justify-between gap-x-4">
        <span>
          Reading
          {share !== null && `, ${reading?.pages_finished} of ${count(pages ?? 0, "page")}`}
        </span>
        {time && <span>{time}</span>}
      </span>
      <Bar share={share} />
    </div>
  );
}

/** How much of a file is done. A part of it moves along while nobody can say. */
export function Bar({ share }: { share: number | null }) {
  return (
    <span aria-hidden="true" className="mt-1.5 block h-1.5 overflow-hidden rounded-full bg-foreground/12">
      <span
        className={cn(
          "block h-full origin-left rounded-full bg-foreground transition-transform duration-500 ease-out",
          share === null && "w-1/3 animate-pass",
        )}
        style={share === null ? undefined : { transform: `scaleX(${share})` }}
      />
    </span>
  );
}
