"use client";

import Link from "next/link";
import { useState } from "react";

import { sayWhy, useApi } from "@/lib/api";
import { count, day, describe, nextLook, type StoredDocument } from "@/lib/documents";
import { RECONNECTING, usePolled } from "@/lib/use-polled";

import { Uploader } from "../upload/uploader";

interface Documents {
  documents: StoredDocument[];
  next: string | null;
  /** How many days after its upload a file is deleted. */
  kept_days: number;
}

const newsIn = (data: Documents) => nextLook(data.documents);

/** Where files are added, and every file with what is left to check in it. */
export function DocumentList() {
  const { data, problem, reconnecting, reload } = usePolled<Documents>("/documents", newsIn);
  const older = useOlder();

  const newest = data?.documents ?? [];
  const known = new Set(newest.map((document) => document.id));
  const all = [...newest, ...older.documents.filter((document) => !known.has(document.id))];
  const next = older.next === undefined ? data?.next : older.next;

  const first = all.find((document) => document.to_review > 0);

  return (
    <>
      {first && (
        <p className="start">
          <Link className="button main" href={`/review?id=${first.id}`}>
            Answer {count(first.to_review, "question")}
          </Link>{" "}
          about {first.filename}
        </p>
      )}
      <Uploader onUploaded={reload} keptDays={data?.kept_days} />
      {problem && <p role="alert">{problem}</p>}
      <p role="status" className="quiet">
        {reconnecting && RECONNECTING}
      </p>
      {!data && !problem && !reconnecting && <p className="quiet">Loading…</p>}
      {data && all.length === 0 && <p className="quiet">Nothing here yet.</p>}
      {all.length > 0 && (
        <ul className="files" aria-label="Your files">
          {all.map((document) => (
            <Row key={document.id} document={document} />
          ))}
        </ul>
      )}
      {older.problem && <p role="alert">{older.problem}</p>}
      {next && (
        <button type="button" className="plain" onClick={() => older.load(next)}>
          Show older files
        </button>
      )}
    </>
  );
}

function Row({ document }: { document: StoredDocument }) {
  const { id, filename, status, to_review: left } = document;
  const step = status === "done" && document.error ? "partly" : status;
  return (
    <li data-step={step}>
      <Link className="name" href={`/documents?id=${id}`} title={filename}>
        {filename}
      </Link>
      <span className="state">{describe(document)}</span>
      {left > 0 && <span className="left">{count(left, "question")}</span>}
      {left === 0 && status === "done" && <span className="left quiet">Nothing to check</span>}
      <span className="kept">Kept until {day(document.kept_until)}</span>
    </li>
  );
}

/** Files beyond the first page. They rarely change, so they are fetched only once. */
function useOlder() {
  const api = useApi();
  const [documents, setDocuments] = useState<StoredDocument[]>([]);
  const [next, setNext] = useState<string | null | undefined>(undefined);
  const [problem, setProblem] = useState<string | null>(null);

  const load = async (before: string) => {
    setProblem(null);
    try {
      const more = await api<Documents>(`/documents?before=${before}`);
      setDocuments((all) => [...all, ...more.documents]);
      setNext(more.next);
    } catch (error) {
      setProblem(sayWhy(error));
    }
  };
  return { documents, next, problem, load };
}
