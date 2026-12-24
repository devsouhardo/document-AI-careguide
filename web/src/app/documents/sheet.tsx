"use client";

import { cn } from "cn";
import { Check, CircleAlert, Pause } from "lucide-react";
import { motion, useInView } from "motion/react";
import Link from "next/link";
import { type Ref, useRef } from "react";

import { Morph } from "@/components/morph";
import { count, day, describe, type StoredDocument } from "@/lib/documents";
import { usePicture } from "@/lib/use-picture";

import { Dot } from "../result/dot";
import { groupOf } from "./groups";

/** What every sheet of paper on the desk looks like. */
export const PAPER = "relative aspect-[210/297] w-full overflow-hidden rounded-md bg-card shadow-sheet";

/** How a sheet arrives, leaves, and makes room for another. */
export const MOVES = {
  layout: "position",
  initial: { opacity: 0, y: -24, rotate: -2 },
  animate: { opacity: 1, y: 0, rotate: 0 },
  exit: { opacity: 0, scale: 0.95, transition: { duration: 0.12 } },
} as const;

/** One file, as the paper it is. A flag sticks out where something waits for an answer. */
export function Sheet({ document, ref }: { document: StoredDocument; ref?: Ref<HTMLLIElement> }) {
  const { id, filename, status, error, paused_until: paused, page_count: pages } = document;
  const { to_review: left } = document;
  const isShort = !error && !paused;
  return (
    <motion.li
      ref={ref}
      {...MOVES}
      className="group relative min-w-0 list-none rounded-md transition-[scale] duration-150 ease-out active:scale-[0.98]"
    >
      <div
        aria-hidden="true"
        className="relative transition-transform duration-250 ease-out group-hover:-translate-y-1"
      >
        {/* The pages under the first one spread a little when the file is pointed at. */}
        {pages !== null && pages > 1 && (
          <>
            <span className="absolute inset-0 origin-bottom-left rotate-2 rounded-md bg-card shadow-sheet transition-transform duration-250 ease-out group-hover:rotate-5" />
            <span className="absolute inset-0 origin-bottom-left rotate-1 rounded-md bg-card shadow-sheet transition-transform duration-250 ease-out group-hover:rotate-2" />
          </>
        )}
        <Front document={document} />
      </div>
      <div className="mt-3 grid gap-px text-[0.8125rem] leading-snug text-muted-foreground tabular-nums">
        {/* The whole sheet can be pressed. */}
        <Link
          className="truncate text-sm font-medium text-foreground no-underline outline-none after:absolute after:inset-0 after:z-10 after:rounded-md focus-visible:after:outline-2 focus-visible:after:outline-offset-4 focus-visible:after:outline-ring"
          href={`/documents?id=${id}`}
          title={filename}
        >
          {filename}
        </Link>
        <span className={cn("wrap-anywhere", groupOf(document) === "problem" && "text-destructive")}>
          {isShort ? <Morph>{describe(document)}</Morph> : describe(document)}
        </span>
        {left > 0 && (
          <span className="absolute top-5 -right-1.5 flex items-center gap-1.5 rounded-md bg-card py-1 pr-2.5 pl-2 text-xs font-semibold text-foreground shadow-sheet transition-transform duration-250 ease-out group-hover:-translate-y-1">
            <Dot />
            {count(left, "question")}
          </span>
        )}
        {left === 0 && status === "done" && (
          <span className="flex items-center gap-1">
            <Check aria-hidden="true" className="size-3.5 flex-none text-success" />
            Nothing to check
          </span>
        )}
        <span>Kept until {day(document.kept_until)}</span>
      </div>
    </motion.li>
  );
}

/** The first page, or what stands for it as long as there is none. */
function Front({ document }: { document: StoredDocument }) {
  const { id, status, page_count: pages, paused_until: paused } = document;
  const frame = useRef<HTMLDivElement>(null);
  // Only the ones that are looked at are fetched.
  const isSeen = useInView(frame, { once: true, margin: "200px" });
  const { picture, broken } = usePicture(
    id,
    isSeen && status === "done" && pages !== null ? 1 : null,
  );
  const isReading = status === "processing" && !paused;
  return (
    <div ref={frame} className={PAPER}>
      {status === "done" && pages === null ? <Grid /> : <Lines />}
      {picture && (
        // The link changes every time, so there is nothing for Next.js to optimize.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={picture.url}
          alt=""
          onError={broken}
          className="absolute inset-0 size-full animate-appear bg-white object-cover object-top dark:brightness-90"
        />
      )}
      {isReading && (
        <span className="absolute inset-x-0 top-0 h-1/3 animate-scan border-b-2 border-foreground/70 bg-linear-to-b from-transparent to-foreground/8" />
      )}
      {(paused || status === "failed") && (
        <span className="absolute inset-0 grid place-items-center">
          <span
            className={cn(
              "grid size-10 place-items-center rounded-full bg-muted",
              status === "failed" && "text-destructive",
            )}
          >
            {paused ? <Pause /> : <CircleAlert />}
          </span>
        </span>
      )}
    </div>
  );
}

function Lines() {
  return (
    <span className="absolute inset-0 grid content-start gap-2.5 p-[12%]">
      {[45, 0, 90, 80, 85, 0, 60].map((width, index) => (
        <span key={index} className="h-1.5 rounded-full bg-muted" style={{ width: `${width}%` }} />
      ))}
    </span>
  );
}

function Grid() {
  return (
    <span className="absolute inset-0 bg-[linear-gradient(var(--line)_1px,transparent_1px),linear-gradient(90deg,var(--line)_1px,transparent_1px)] bg-[size:33.4%_8%] before:absolute before:inset-x-0 before:top-0 before:h-[8%] before:bg-success-fill/20" />
  );
}
