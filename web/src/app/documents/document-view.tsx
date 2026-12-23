"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { count, describe, type DocumentStatus, nextLook } from "@/lib/documents";
import { RECONNECTING, usePolled } from "@/lib/use-polled";

import { Result } from "../result/result";
import { Sheets } from "../result/sheets";
import { Pages } from "./pages";

const newsIn = (data: DocumentStatus) => nextLook([data]);

export function DocumentView() {
  const id = useSearchParams().get("id");
  if (!id) return <p role="alert">This address names no file.</p>;
  return <OneDocument key={id} id={id} />;
}

function OneDocument({ id }: { id: string }) {
  const { data, problem, reconnecting } = usePolled<DocumentStatus>(
    `/documents/${encodeURIComponent(id)}/status`,
    newsIn,
  );
  if (!data) {
    if (problem) return <p role="alert">{problem === "Not found" ? "There is no such file." : problem}</p>;
    return (
      <p role="status" className="quiet">
        {reconnecting ? RECONNECTING : "Loading…"}
      </p>
    );
  }
  const { pages, status } = data;
  const done = pages.filter((page) => page.state === "done").length;
  const reading = status === "processing" && !data.paused_until;
  return (
    <>
      <p>
        <Link href="/">All files</Link>
      </p>
      <h1>{data.filename}</h1>
      <p role="status" data-step={status} className="summary">
        {reading && pages.length > 0
          ? `Reading, ${done} of ${count(pages.length, "page")} finished`
          : describe(data)}
        {data.to_review > 0 && ` · ${count(data.to_review, "value")} to check`}
      </p>
      <p role="status" className="quiet">
        {reconnecting && RECONNECTING}
      </p>
      <Pages pages={pages} />
      {status !== "failed" && (
        <Result documentId={id} pages={pages} version={`${status} ${done}`} />
      )}
      {status === "done" && data.page_count === null && <Sheets documentId={id} />}
    </>
  );
}
