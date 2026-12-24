"use client";

import { cn } from "cn";
import { Check, ChevronRight, CircleAlert, Pause } from "lucide-react";
import { motion, useInView } from "motion/react";
import Link from "next/link";
import { type Ref, useRef } from "react";

import { Morph } from "@/components/morph";
import { count, day, describe, shareRead, type StoredDocument, timeLeft } from "@/lib/documents";
import { usePicture } from "@/lib/use-picture";

import { Dot } from "../result/dot";
import { groupOf } from "./groups";

/** What a sheet of paper looks like. */
export const PAPER = "relative aspect-[210/297] w-full overflow-hidden rounded-md bg-card shadow-sheet";

/** What a file looks like in the list, also while it is on its way. */
export const CARD =
  "relative flex min-w-0 list-none gap-4 rounded-2xl bg-card p-3.5 shadow-sheet";

/** How a file arrives, leaves, and makes room for another. */
export const MOVES = {
  layout: "position",
  initial: { opacity: 0, y: -12 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, scale: 0.97, transition: { duration: 0.12 } },
} as const;

/** One file: its first page, where it has got to, and what waits for an answer. */
export function Sheet({ document, ref }: { document: StoredDocument; ref?: Ref<HTMLLIElement> }) {
  const { id, filename, status, error, paused_until: paused, page_count: pages } = document;
  const { to_review: left, reading } = document;
  const isShort = !error && !paused;
  const isReading = status === "processing" && !paused;
  const share = shareRead(document);
  const time = timeLeft(reading?.seconds_left);
  return (
    <motion.li
      ref={ref}
      {...MOVES}
      className={cn(
        CARD,
        "group transition-[scale,background-color] duration-150 ease-out hover:bg-muted active:scale-[0.99]",
      )}
    >
      <div aria-hidden="true" className="relative w-18 flex-none self-start">
        {/* The pages under the first one spread a little when the file is pointed at. */}
        {pages !== null && pages > 1 && (
          <span className="absolute inset-0 origin-bottom-left rotate-2 rounded-md bg-card shadow-sheet transition-transform duration-250 ease-out group-hover:rotate-5" />
        )}
        <Front document={document} />
      </div>
      <div className="flex min-w-0 flex-1 flex-col text-[0.8125rem] leading-snug text-muted-foreground tabular-nums">
        {/* The whole card can be pressed. */}
        <Link
          className="line-clamp-2 text-[0.9375rem] font-medium wrap-anywhere text-foreground no-underline outline-none after:absolute after:inset-0 after:z-10 after:rounded-2xl focus-visible:after:outline-2 focus-visible:after:outline-offset-2 focus-visible:after:outline-ring"
          href={`/documents?id=${id}`}
          title={filename}
        >
          {filename}
        </Link>
        <span
          className={cn("mt-0.5 wrap-anywhere", groupOf(document) === "problem" && "text-destructive")}
        >
          {isShort ? <Morph>{describe(document)}</Morph> : describe(document)}
          {share !== null &&
            !paused &&
            `, ${reading?.pages_finished} of ${count(pages ?? 0, "page")}`}
        </span>
        {isReading && <Bar share={share} />}
        {time && <span>{time}</span>}
        <span className="mt-auto flex flex-wrap items-center justify-between gap-x-3 gap-y-1 pt-2">
          {left > 0 && (
            <span className="flex items-center gap-1.5 font-semibold text-foreground">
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
          <span className="text-xs">Kept until {day(document.kept_until)}</span>
        </span>
      </div>
      <ChevronRight
        aria-hidden="true"
        className="size-4 flex-none self-center text-muted-foreground transition-transform duration-150 ease-out group-hover:translate-x-0.5"
      />
    </motion.li>
  );
}

/** How much of a file is done. A part of it moves along while nobody can say. */
export function Bar({ share }: { share: number | null }) {
  return (
    <span aria-hidden="true" className="my-1.5 block h-1.5 overflow-hidden rounded-full bg-foreground/12">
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
              "grid size-9 place-items-center rounded-full bg-muted",
              status === "failed" && "text-destructive",
            )}
          >
            {paused ? <Pause className="size-4" /> : <CircleAlert className="size-4" />}
          </span>
        </span>
      )}
    </div>
  );
}

function Lines() {
  return (
    <span className="absolute inset-0 grid content-start gap-1.5 p-[12%]">
      {[45, 0, 90, 80, 85, 0, 60].map((width, index) => (
        <span key={index} className="h-1 rounded-full bg-muted" style={{ width: `${width}%` }} />
      ))}
    </span>
  );
}

function Grid() {
  return (
    <span className="absolute inset-0 bg-[linear-gradient(var(--line)_1px,transparent_1px),linear-gradient(90deg,var(--line)_1px,transparent_1px)] bg-[size:33.4%_8%] before:absolute before:inset-x-0 before:top-0 before:h-[8%] before:bg-success-fill/20" />
  );
}
