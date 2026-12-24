"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";

import {
  count,
  day,
  describe,
  type DocumentStatus,
  isBeingRead,
  nextLook,
  noSuchFile,
  QUESTIONS_WAIT,
  tries,
} from "@/lib/documents";
import { RECONNECTING, usePolled } from "@/lib/use-polled";

import { Result } from "../result/result";
import { Sheets } from "../result/sheets";
import { DeleteFile } from "./delete-file";
import { Pages } from "./pages";
import { ReadAgain } from "./read-again";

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
  if (!data) {
    if (problem) return <p role="alert">{noSuchFile(problem)}</p>;
    return (
      <p role="status" className="quiet">
        {reconnecting ? RECONNECTING : "Loading…"}
      </p>
    );
  }
  const { pages, status } = data;
  const done = pages.filter((page) => page.state === "done").length;
  const reading = isBeingRead(data) && !data.paused_until;
  return (
    <>
      <p>
        <Link href="/">All files</Link>
      </p>
      <h1>{data.filename}</h1>
      <p role="status" data-step={status} className="summary">
        {reading && pages.length > 0
          ? `Reading, ${done} of ${count(pages.length, "page")} finished`
          : describe(data) + (status === "failed" ? tries(data.attempts) : "")}
        {data.to_review > 0 && ` · ${count(data.to_review, "question")}`}
      </p>
      {data.to_review > 0 && (
        <p>
          <Link className="button main" href={`/review?id=${id}`}>
            Answer {count(data.to_review, "question")}
          </Link>
        </p>
      )}
      {isBeingRead(data) && <p className="quiet">{QUESTIONS_WAIT}.</p>}
      {status === "done" && (
        <p>
          <Link href={`/compare?left=${id}`}>Compare with another file</Link>
        </p>
      )}
      <p role="status" className="quiet">
        {reconnecting && RECONNECTING}
      </p>
      <Pages pages={pages} />
      <ReadAgain file={data} onStarted={reload} />
      <p className="quiet">
        Kept until {day(data.kept_until)}. Then the file is deleted for good, with everything read
        from it.
      </p>
      <DeleteFile file={data} />
      <Result
        documentId={id}
        pages={pages}
        version={`${status} ${done}`}
        reading={isBeingRead(data)}
      />
      {status === "done" && data.page_count === null && <Sheets documentId={id} />}
    </>
  );
}
