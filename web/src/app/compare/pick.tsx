"use client";

import { ArrowLeftRight, Columns2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, Fragment, useEffect, useState } from "react";

import { Button, buttonVariants } from "@/components/ui/button";
import { type Api, sayWhy, useApi } from "@/lib/api";
import { type Comparison, type Side, SIDES } from "@/lib/comparisons";
import { count, type StoredDocument } from "@/lib/documents";

import { Dot } from "../result/dot";

/** Compares two files and goes to the answer, whose address can be opened again. */
export async function compare(api: Api, left: string, right: string): Promise<string> {
  const made = await api<Comparison>("/comparisons", {
    method: "POST",
    body: JSON.stringify({ left_document_id: left, right_document_id: right }),
  });
  return `/compare?id=${made.id}`;
}

export function Pick({ first }: { first: string }) {
  const api = useApi();
  const router = useRouter();
  const { files, reading, problem: notLoaded } = useFinished();
  const [chosen, setChosen] = useState<Record<Side, string>>({ left: first, right: "" });
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  if (notLoaded) return <p role="alert">{notLoaded}</p>;
  if (!files) return <p className="m-0 text-muted-foreground">Loading…</p>;
  if (files.length < 2) {
    return (
      <div className="mx-auto grid max-w-4xl gap-6">
        <Head />
        <div className="grid justify-items-center gap-3 rounded-2xl border-2 border-dashed border-foreground/15 px-5 py-12 text-center">
          <Columns2 aria-hidden="true" className="size-8 text-muted-foreground" />
          <p className="m-0 font-medium">You need two files that have been read</p>
          <p className="m-0 max-w-md text-sm text-balance text-muted-foreground">
            {reading
              ? "Another file is still being read. Come back when it is finished."
              : "To try it, upload our samples: the correct invoices, and the ones with mistakes."}
          </p>
          <Link href="/" className={buttonVariants()}>
            {files.length === 0 ? "Add your files" : "Add another file"}
          </Link>
        </div>
      </div>
    );
  }

  const start = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setProblem(null);
    try {
      router.push(await compare(api, chosen.left, chosen.right));
    } catch (error) {
      setProblem(sayWhy(error));
      setBusy(false);
    }
  };
  const open = SIDES.flatMap(([side]) => files.find((file) => file.id === chosen[side]) ?? []).filter(
    (file) => file.to_review > 0,
  );
  return (
    <div className="mx-auto grid max-w-4xl gap-6">
      <Head />
      <form onSubmit={start} className="grid gap-5 rounded-2xl bg-card p-4 shadow-sheet sm:p-6">
        <div className="grid items-end gap-4 sm:grid-cols-[1fr_auto_1fr]">
          {SIDES.map(([side, name]) => {
            const other = chosen[side === "left" ? "right" : "left"];
            return (
              <Fragment key={side}>
                {side === "right" && (
                  <Button
                    variant="outline"
                    aria-label="Swap the two files"
                    title="Swap"
                    className="size-12 justify-self-center rounded-xl p-0 max-sm:rotate-90"
                    onClick={() => setChosen({ left: chosen.right, right: chosen.left })}
                  >
                    <ArrowLeftRight aria-hidden="true" className="size-4" />
                  </Button>
                )}
                <label className="min-w-0 text-sm font-medium">
                  {name} file
                  <select
                    required
                    // An address can name a file that isn't in the list.
                    value={files.some((file) => file.id === chosen[side]) ? chosen[side] : ""}
                    onChange={(event) => setChosen({ ...chosen, [side]: event.target.value })}
                    className="mt-1.5 block h-12 w-full rounded-xl border border-[var(--edge)] bg-card px-3 text-base font-normal text-foreground"
                  >
                    <option value="">Choose a file</option>
                    {files.map((file) => (
                      <option key={file.id} value={file.id} disabled={file.id === other}>
                        {nameIn(files, file)}
                      </option>
                    ))}
                  </select>
                </label>
              </Fragment>
            );
          })}
        </div>
        {open.length > 0 && (
          <div className="grid gap-2 rounded-xl bg-muted px-4 py-3 text-sm">
            <p className="m-0">
              Answer the questions first to get a clear result. Values that nobody confirmed come
              out as unsure.
            </p>
            <div className="flex flex-wrap gap-2">
              {open.map(({ id, filename, to_review: left }) => (
                <Link
                  key={id}
                  href={`/review?id=${id}`}
                  className={buttonVariants({ variant: "outline", size: "sm", className: "max-w-full shrink" })}
                >
                  <Dot />
                  <span className="truncate">
                    {count(left, "question")} in {filename}
                  </span>
                </Link>
              ))}
            </div>
          </div>
        )}
        <Button type="submit" size="lg" disabled={busy} className="sm:justify-self-start">
          {busy ? "Comparing…" : "Compare"}
        </Button>
        {problem && (
          <p role="alert" className="m-0 text-destructive">
            {problem}
          </p>
        )}
      </form>
      <p className="m-0 text-sm text-muted-foreground">
        Files that are still being read, or couldn’t be, aren’t listed.
      </p>
    </div>
  );
}

/** What this page is for. Its name alone doesn't say it. */
function Head() {
  return (
    <div>
      <h1 className="m-0 text-3xl tracking-tighter sm:text-4xl">Compare two files</h1>
      <p className="mt-2 mb-0 max-w-2xl text-muted-foreground">
        For two files that should hold the same invoices, such as what your suppliers sent and your
        own list. It finds what differs, and what is missing in one of them.
      </p>
    </div>
  );
}

/** With the time of the upload when another file has the same name. */
function nameIn(files: StoredDocument[], { id, filename, created_at: at }: StoredDocument): string {
  if (!files.some((other) => other.id !== id && other.filename === filename)) return filename;
  // With seconds, because the same file is often uploaded again right away.
  const when = new Date(at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "medium" });
  // The time comes first, because a phone cuts off the end of a long name.
  return `${when}, ${filename}`;
}

/** Every file that has been read, newest first. The API sends them in parts. */
function useFinished() {
  const api = useApi();
  const [files, setFiles] = useState<StoredDocument[] | null>(null);
  const [reading, setReading] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    const control = new AbortController();
    const { signal } = control;
    const fetchAll = async () => {
      const all: StoredDocument[] = [];
      for (let before: string | null = ""; before !== null; ) {
        const path: string = before ? `/documents?before=${before}` : "/documents";
        const part: { documents: StoredDocument[]; next: string | null } = await api(path, {
          signal,
        });
        all.push(...part.documents);
        before = part.next;
      }
      setReading(all.some((file) => file.status === "processing"));
      setFiles(all.filter((file) => file.status === "done"));
    };
    fetchAll().catch((error: unknown) => {
      if (!signal.aborted) setProblem(sayWhy(error));
    });
    return () => control.abort();
  }, [api]);
  return { files, reading, problem };
}
