"use client";

import { Check, ChevronLeft, Columns2 } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useRef, useState } from "react";

import { buttonVariants } from "@/components/ui/button";
import {
  count,
  describe,
  type DocumentStatus,
  isBeingRead,
  nextLook,
  noSuchFile,
  QUESTIONS_WAIT,
  tries,
} from "@/lib/documents";
import { RECONNECTING, usePolled } from "@/lib/use-polled";

import { Dot } from "../result/dot";
import { Result } from "../result/result";
import { Sheets } from "../result/sheets";
import { useResults } from "../result/use-results";
import { type Choice, Chosen, More } from "./more";
import { RetryFailed } from "./read-again";

const WIDE = "max-sm:order-2 max-sm:h-11 max-sm:basis-full";

const newsIn = (data: DocumentStatus) => nextLook([data]);

export function DocumentView() {
  const id = useSearchParams().get("id");
  if (!id) return <p role="alert">This address names no file.</p>;
  return <OneDocument key={id} id={id} />;
}

function OneDocument({ id }: { id: string }) {
  const { data, problem, reconnecting, reload } = usePolled<DocumentStatus>(
    `/documents/${encodeURIComponent(id)}/status`,
    newsIn,
  );
  if (data) return <File file={data} reconnecting={reconnecting} onChanged={reload} />;
  if (problem) return <p role="alert">{noSuchFile(problem)}</p>;
  return (
    <p role="status" className="quiet">
      {reconnecting ? RECONNECTING : "Loading…"}
    </p>
  );
}

function File({
  file,
  reconnecting,
  onChanged,
}: {
  file: DocumentStatus;
  reconnecting: boolean;
  onChanged: () => void;
}) {
  const { id, status, pages, to_review: left } = file;
  const [choice, setChoice] = useState<Choice | null>(null);
  const more = useRef<HTMLButtonElement>(null);
  const done = pages.filter((page) => page.state === "done").length;
  const results = useResults(id, `${status} ${done}`);
  const invoices = results.data?.complete ? results.data.invoices.length : 0;
  return (
    <div className="grid gap-5">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <Link href="/" className={buttonVariants({ variant: "outline", className: "pl-2.5" })}>
          <ChevronLeft aria-hidden="true" className="size-4" />
          Files
        </Link>
        <div className="min-w-0 flex-1 max-lg:order-1 max-lg:basis-full">
          <h1 className="m-0 text-xl leading-snug font-semibold tracking-tight">{file.filename}</h1>
          <p
            role="status"
            data-step={status}
            className="m-0 flex flex-wrap items-center gap-x-2 gap-y-1 text-[0.9375rem] text-muted-foreground data-[step=failed]:text-destructive"
          >
            <span>{progress(file, done, invoices)}</span>
            {left > 0 && (
              <span className="flex items-center gap-1.5">
                <Dot />
                {count(left, "question")}
              </span>
            )}
            {left === 0 && status === "done" && !file.error && (
              <span className="flex items-center gap-1">
                <Check aria-hidden="true" className="size-4 flex-none text-success" />
                Nothing to check
              </span>
            )}
          </p>
        </div>
        {/* On a phone, what is left to do gets a row of its own below the name. */}
        <div className="ml-auto flex flex-wrap justify-end gap-2 max-sm:contents">
          {left > 0 && (
            <Link className={buttonVariants({ className: WIDE })} href={`/review?id=${id}`}>
              Answer {count(left, "question")}
            </Link>
          )}
          <RetryFailed file={file} className={WIDE} onStarted={onChanged} />
          {status === "done" && (
            <Link
              className={buttonVariants({ variant: "outline", className: "max-sm:ml-auto" })}
              href={`/compare?left=${id}`}
              aria-label="Compare with another file"
            >
              <Columns2 aria-hidden="true" className="size-4" />
              <span>
                Compare<span className="max-sm:hidden"> with another file</span>
              </span>
            </Link>
          )}
          <More file={file} button={more} onChoose={setChoice} />
        </div>
      </div>
      {choice && (
        <Chosen
          file={file}
          choice={choice}
          onChanged={onChanged}
          onClose={() => {
            setChoice(null);
            more.current?.focus();
          }}
        />
      )}
      {isBeingRead(file) && (
        <p className="m-0 text-muted-foreground">
          {QUESTIONS_WAIT}.
          {results.data && results.data.invoices.length > 0 && " The file is still being read, so these results may change."}
        </p>
      )}
      <p role="status" className="m-0 text-muted-foreground empty:hidden">
        {reconnecting && RECONNECTING}
      </p>
      <Result file={file} results={results} />
      {status === "done" && file.page_count === null && <Sheets documentId={id} />}
    </div>
  );
}

/** Where the file has got to, and once it is read, how much was found in it. */
function progress(file: DocumentStatus, done: number, invoices: number): string {
  const { status, pages, page_count: size, error } = file;
  if (isBeingRead(file) && !file.paused_until && pages.length > 0) {
    return `Reading, ${done} of ${count(pages.length, "page")} finished`;
  }
  if (status === "done" && !error && invoices > 0) {
    return `Done, ${count(invoices, "invoice")}${size === null ? "" : ` on ${count(size, "page")}`}`;
  }
  return describe(file) + (status === "failed" ? tries(file.attempts) : "");
}
