"use client";

import { ArrowRight } from "lucide-react";
import { motion } from "motion/react";
import Link from "next/link";

import { Morph } from "@/components/morph";
import { buttonVariants } from "@/components/ui/button";
import { count, type StoredDocument } from "@/lib/documents";
import type { Box } from "@/lib/results";
import { usePicture } from "@/lib/use-picture";

import { useResults } from "../result/use-results";
import { itemsOf, nextOpen } from "../review/questions";
import { whichOne, wordingOf } from "../review/wording";

/** The first thing to answer, with its place on the page, so that nobody has to look for it. */
export function NextQuestion({ document }: { document: StoredDocument }) {
  const { id, filename, to_review: left } = document;
  // Without the results, the way to the questions is still here.
  const { data } = useResults(id, `${left}`);
  const item = data && nextOpen(itemsOf(data), null, new Set());
  const place = item?.place?.kind === "page" ? item.place : null;

  return (
    <section
      aria-label="Next question"
      className="grid animate-enter overflow-hidden rounded-3xl bg-card shadow-sheet md:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]"
    >
      <Peek documentId={id} page={place?.page ?? null} box={place?.box ?? null} />
      <div className="flex min-w-0 flex-col p-5 sm:p-7 md:min-h-88">
        {item && (
          <div key={item.key} className="mb-6 animate-enter">
            <p className="m-0 text-sm text-muted-foreground">
              {whichOne(item)}
            </p>
            <p className="mt-1 mb-0 leading-snug font-medium">{wordingOf(item).question}</p>
            <p className="mt-2 mb-0 text-2xl leading-tight font-semibold tracking-tight wrap-anywhere">
              {item.shown}
            </p>
            <p className="mt-3 mb-0 line-clamp-4 text-sm text-muted-foreground">
              {item.why.join(". ")}
            </p>
          </div>
        )}
        <div className="mt-auto grid gap-2">
          <Link
            className={buttonVariants({ size: "lg", className: "group w-full" })}
            href={`/review?id=${id}`}
          >
            <Morph>{`Answer ${count(left, "question")}`}</Morph>
            <ArrowRight
              aria-hidden="true"
              className="transition-transform duration-150 ease-out group-hover:translate-x-0.5"
            />
          </Link>
          <span className="truncate text-center text-[0.8125rem] text-muted-foreground">
            about {filename}
          </span>
        </div>
      </div>
    </section>
  );
}

/**
 * A look at the page through a window. The value is in the middle, unless that would show more than
 * a little of the desk beside the page.
 */
function Peek({
  documentId,
  page,
  box,
}: {
  documentId: string;
  page: number | null;
  box: Box | null;
}) {
  const { picture, broken } = usePicture(documentId, page);
  const percent = (part: number) => `${part * 100}%`;
  const [x, y] = box ? [(box.left + box.right) / 2, (box.top + box.bottom) / 2] : [0.5, 0.2];
  return (
    <div aria-hidden="true" className="@container-size relative h-52 overflow-hidden bg-desk [--wide:165cqw] sm:h-72 sm:[--wide:120cqw] md:h-auto">
      {picture && (
        <motion.div
          key={`${page} ${x} ${y}`}
          className="absolute w-(--wide) bg-white shadow-sheet"
          style={{
            aspectRatio: `${picture.width} / ${picture.height}`,
            left: `clamp(100cqw - var(--wide) - 1.5rem, 50cqw - ${x} * var(--wide), 1.5rem)`,
            top: `min(1.5rem, 50cqh - ${(y * picture.height) / picture.width} * var(--wide))`,
          }}
          initial={{ y: 32, opacity: 0 }}
          animate={{ y: 0, opacity: 1 }}
          transition={{ type: "spring", duration: 0.8, bounce: 0 }}
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={picture.url}
            alt=""
            onError={broken}
            className="block size-full dark:brightness-90"
          />
          {box && (
            <div
              className="mark"
              style={{
                left: percent(box.left),
                top: percent(box.top),
                width: percent(box.right - box.left),
                height: percent(box.bottom - box.top),
              }}
            />
          )}
        </motion.div>
      )}
    </div>
  );
}
