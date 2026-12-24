"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";

import { Morph } from "@/components/morph";
import { buttonVariants } from "@/components/ui/button";
import { count, type StoredDocument } from "@/lib/documents";

import { useResults } from "../result/use-results";
import { itemsOf, nextOpen } from "../review/questions";
import { whichOne, wordingOf } from "../review/wording";

/** The first thing to answer, in one quiet row. The files below are what the page is about. */
export function NextQuestion({ document }: { document: StoredDocument }) {
  const { id, filename, to_review: left } = document;
  // Without the results, the way to the questions is still here.
  const { data } = useResults(id, `${left}`);
  const item = data && nextOpen(itemsOf(data), null, new Set());

  return (
    <section
      aria-label="Next question"
      className="flex animate-enter flex-wrap items-center gap-x-6 gap-y-3 rounded-2xl bg-card px-4 py-3 shadow-sheet"
    >
      {/* As high as its two lines from the start, so that nothing jumps when they come. */}
      <div className="min-h-10 min-w-0 flex-1 basis-60 text-[0.8125rem] leading-5 text-muted-foreground">
        {item && (
          <p className="m-0 text-sm leading-5 wrap-anywhere text-foreground">
            {wordingOf(item).question}{" "}
            {/* A question about the whole invoice has no value, only the pages named below. */}
            {item.field !== "checks" && <strong className="font-semibold">{item.shown}</strong>}
          </p>
        )}
        <p className="m-0 wrap-anywhere">
          {item && `${whichOne(item)}, `}in {filename}
        </p>
      </div>
      <Link
        className={buttonVariants({ variant: "outline", className: "group" })}
        href={`/review?id=${id}`}
      >
        <Morph>{`Answer ${count(left, "question")}`}</Morph>
        <ArrowRight
          aria-hidden="true"
          className="transition-transform duration-150 ease-out group-hover:translate-x-0.5"
        />
      </Link>
    </section>
  );
}
