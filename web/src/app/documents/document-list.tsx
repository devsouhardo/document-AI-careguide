"use client";

import { AnimatePresence } from "motion/react";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { sayWhy, useApi } from "@/lib/api";
import { nextLook, type StoredDocument } from "@/lib/documents";
import { queryOf } from "@/lib/search";
import { RECONNECTING, usePolled } from "@/lib/use-polled";

import { SearchView } from "../search/search-view";
import { Arriving } from "../upload/arriving";
import { Upload } from "../upload/upload-panel";
import { useUploads } from "../upload/use-uploads";
import { Columns, FileRow } from "./file-row";

interface Documents {
  documents: StoredDocument[];
  next: string | null;
  /** How many days after its upload a file is deleted. */
  kept_days: number;
}

const newsIn = (data: Documents) => nextLook(data.documents);

/** Every file in one list, with a search and a way to add more. */
export function DocumentList() {
  const { data, problem, reconnecting, reload } = usePolled<Documents>("/documents", newsIn);
  const router = useRouter();
  const params = useSearchParams();
  const older = useOlder();
  const { uploads, add, cancel, retry } = useUploads(reload);

  const newest = data?.documents ?? [];
  const known = new Set(newest.map((document) => document.id));
  const all = [...newest, ...older.documents.filter((document) => !known.has(document.id))];
  const next = older.next === undefined ? data?.next : older.next;
  const isEmpty = data !== null && all.length === 0 && uploads.length === 0;
  const isSearching = queryOf((part) => params.get(part)) !== "";

  const upload = (
    <Upload
      isOpen={isEmpty && !isSearching}
      keptDays={data?.kept_days}
      add={(files) => {
        add(files);
        // They would be out of sight behind the results of a search.
        if (isSearching) router.push("/");
      }}
    />
  );
  return (
    <SearchView
      title="Files"
      isShown={all.length > 0}
      action={(data || problem) && !(isEmpty && !isSearching) && upload}
    >
      {(problem || reconnecting) && (
        <div className="mb-4">
          {problem && <p role="alert">{problem}</p>}
          <p role="status" className="m-0 text-sm text-muted-foreground">
            {reconnecting && RECONNECTING}
          </p>
        </div>
      )}
      {!data && !problem && <p className="m-0 text-muted-foreground">Loading…</p>}
      {isEmpty && !isSearching && upload}
      {!isEmpty && data && <Columns />}
      <Arriving uploads={uploads} cancel={cancel} retry={retry} />
      {all.length > 0 && (
        <ul className="relative m-0 p-0" aria-label="Your files">
          <AnimatePresence initial={false} mode="popLayout">
            {all.toSorted((one, other) => rank(one) - rank(other)).map((document) => (
              <FileRow key={document.id} document={document} />
            ))}
          </AnimatePresence>
        </ul>
      )}
      {older.problem && <p role="alert">{older.problem}</p>}
      {next && (
        <Button variant="outline" className="mx-auto mt-6 flex" onClick={() => older.load(next)}>
          Show older files
        </Button>
      )}
    </SearchView>
  );
}

/** What is going on comes first, then what waits for a person. Among equals, the newest does. */
function rank({ status, paused_until: paused, to_review: left }: StoredDocument): number {
  if (status === "processing" && !paused) return 0;
  return left > 0 ? 1 : 2;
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
