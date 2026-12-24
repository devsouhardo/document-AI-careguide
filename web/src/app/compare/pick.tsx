"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useState } from "react";

import { type Api, sayWhy, useApi } from "@/lib/api";
import { type Comparison, type Side, SIDES } from "@/lib/comparisons";
import type { StoredDocument } from "@/lib/documents";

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
  if (!files) return <p className="quiet">Loading…</p>;
  if (files.length < 2) {
    return (
      <>
        <h1>Compare two files</h1>
        <p>
          You need two files that have been read.{" "}
          <Link href="/">{files.length === 0 ? "Add your files" : "Add another file"}</Link>
        </p>
        {reading && <p>Another file is still being read. Come back when it is finished.</p>}
      </>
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
  return (
    <>
      <h1>Compare two files</h1>
      <p>For example, the invoices you received and your own list of them.</p>
      <form className="pick" onSubmit={start}>
        {SIDES.map(([side, name]) => {
          const other = chosen[side === "left" ? "right" : "left"];
          return (
            <label key={side}>
              {name} file
              <select
                required
                // An address can name a file that isn't in the list.
                value={files.some((file) => file.id === chosen[side]) ? chosen[side] : ""}
                onChange={(event) => setChosen({ ...chosen, [side]: event.target.value })}
              >
                <option value="">Choose a file</option>
                {files.map((file) => (
                  <option key={file.id} value={file.id} disabled={file.id === other}>
                    {nameIn(files, file)}
                  </option>
                ))}
              </select>
            </label>
          );
        })}
        <button type="submit" disabled={busy}>
          {busy ? "Comparing…" : "Compare"}
        </button>
      </form>
      {problem && <p role="alert">{problem}</p>}
      <p className="quiet">Files that are still being read, or couldn’t be, aren’t listed.</p>
    </>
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
