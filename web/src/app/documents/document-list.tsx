"use client";

import NumberFlow from "@number-flow/react";
import { AnimatePresence } from "motion/react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { sayWhy, useApi } from "@/lib/api";
import { count, nextLook, QUESTIONS_WAIT, type StoredDocument } from "@/lib/documents";
import { RECONNECTING, usePolled } from "@/lib/use-polled";

import { SearchView } from "../search/search-view";
import { Uploader } from "../upload/uploader";
import { GroupBar } from "./group-bar";
import { type Group, groupOf, sizesOf } from "./groups";
import { NextQuestion } from "./next-question";
import { Sheet } from "./sheet";

interface Documents {
  documents: StoredDocument[];
  next: string | null;
  /** How many days after its upload a file is deleted. */
  kept_days: number;
}

const newsIn = (data: Documents) => nextLook(data.documents);

/** What is left to do, a search, the next thing to answer, and every file. */
export function DocumentList() {
  const { data, problem, reconnecting, reload } = usePolled<Documents>("/documents", newsIn);
  const router = useRouter();
  const older = useOlder();
  const [chosen, setChosen] = useState<Group | null>(null);

  const newest = data?.documents ?? [];
  const known = new Set(newest.map((document) => document.id));
  const all = [...newest, ...older.documents.filter((document) => !known.has(document.id))];
  const next = older.next === undefined ? data?.next : older.next;

  const first = all.find((document) => document.to_review > 0);
  const sizes = sizesOf(all);
  // The last file of a group may just have left it.
  const group = chosen && sizes[chosen] > 0 ? chosen : null;
  const shown = all.filter((document) => !group || groupOf(document) === group);

  return (
    <div className="grid grid-cols-1 gap-6">
      <Headline documents={data && all} isAll={!next} />
      {(problem || reconnecting) && (
        <div>
          {problem && <p role="alert">{problem}</p>}
          <p role="status" className="m-0 text-sm text-muted-foreground">
            {reconnecting && RECONNECTING}
          </p>
        </div>
      )}
      <SearchView isShown={all.length > 0}>
        {first && <NextQuestion key={first.id} document={first} />}
        <div className="grid animate-enter grid-cols-1 gap-6 [animation-delay:80ms]">
          <Uploader
            onUploaded={reload}
            // They would be out of sight behind the results of a search.
            onDropped={() => router.push("/")}
            keptDays={data?.kept_days}
            isMain={!first}
            isAlone={data !== null && all.length === 0}
            head={all.length > 0 && <GroupBar sizes={sizes} chosen={group} onChoose={setChosen} />}
          >
            {all.length > 0 && (
              <ul className="contents" aria-label="Your files">
                <AnimatePresence initial={false} mode="popLayout">
                  {shown.map((document) => (
                    <Sheet key={document.id} document={document} />
                  ))}
                </AnimatePresence>
              </ul>
            )}
          </Uploader>
          {older.problem && <p role="alert">{older.problem}</p>}
          {next && (
            <Button
              variant="outline"
              className="justify-self-center"
              onClick={() => older.load(next)}
            >
              Show older files
            </Button>
          )}
        </div>
      </SearchView>
    </div>
  );
}

/** Where things stand, as one would say it. */
function Headline({
  documents,
  isAll,
}: {
  documents: StoredDocument[] | null;
  /** False when there are older files that aren't loaded. Then the numbers leave them out. */
  isAll: boolean;
}) {
  if (!documents) {
    return (
      <div>
        <h1 className="m-0 text-3xl tracking-tighter text-muted-foreground sm:text-4xl">Your files</h1>
        <p className="mt-2 mb-0 text-muted-foreground">Loading…</p>
      </div>
    );
  }
  const questions = documents.reduce((sum, document) => sum + document.to_review, 0);
  const asked = documents.filter((document) => document.to_review > 0).length;
  const { reading, problem } = sizesOf(documents);
  const files = isAll ? count(documents.length, "file") : `the newest ${documents.length} files`;

  // Never "the rest is fine" while that isn't known.
  const rest =
    problem > 0
      ? `${count(problem, "other file")} couldn’t be read completely.`
      : reading > 0
        ? `${count(reading, "other file")} ${reading === 1 ? "is" : "are"} still being read.`
        : "The rest needs nothing from you.";
  const [title, more] =
    documents.length === 0
      ? ["Start with an invoice", "Nothing here yet."]
      : questions > 0
        ? [null, asked < documents.length
              ? `In ${asked} of ${files}. ${rest}`
              : `In ${files}.`]
        : reading > 0
          ? [`Reading ${count(reading, "file")}`, `${QUESTIONS_WAIT}.`]
          : problem > 0
            ? ["No questions left", `But ${count(problem, "file")} couldn’t be read completely.`]
            : ["All done", `Nothing left to answer in ${files}.`];
  return (
    <div className="animate-enter">
      <h1 className="m-0 text-3xl leading-tight tracking-tighter sm:text-4xl">
        {title ?? (
          <>
            {/* It rolls one digit at a time, which nobody should have to listen to. */}
            <span className="sr-only">{questions}</span>
            <NumberFlow
              aria-hidden="true"
              value={questions}
              // Browsers before Chrome 125 leave out only half of what the width does, and the number
              // would stick out on the left.
              className="[--number-flow-mask-height:0.08em] [--number-flow-mask-width:0px]"
            />{" "}
            {questions === 1 ? "question" : "questions"} left
          </>
        )}
      </h1>
      <p className="mt-2 mb-0 text-muted-foreground">{more}</p>
    </div>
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
