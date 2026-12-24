"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

import { ApiError, sayWhy, useApi } from "@/lib/api";
import type { StoredDocument } from "@/lib/documents";

/** Deletes a file after asking once more, here in the page. */
export function DeleteFile({ file }: { file: StoredDocument }) {
  const api = useApi();
  const router = useRouter();
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const question = useId();
  const start = useRef<HTMLButtonElement>(null);
  const keep = useRef<HTMLButtonElement>(null);
  const asked = useRef(false);

  // The focus follows the question, and goes back when it is answered with no.
  useEffect(() => {
    if (asking) keep.current?.focus();
    else if (asked.current) start.current?.focus();
    asked.current = asking;
  }, [asking]);

  const cancel = () => {
    if (busy) return;
    setAsking(false);
    setProblem(null);
  };
  const remove = async () => {
    if (busy) return;
    setBusy(true);
    setProblem(null);
    try {
      await api(`/documents/${file.id}`, { method: "DELETE" });
    } catch (error) {
      // It may be gone already, deleted in another tab.
      if (!(error instanceof ApiError && error.status === 404)) {
        setBusy(false);
        return setProblem(sayWhy(error));
      }
    }
    router.push("/");
  };

  if (!asking) {
    return (
      <p>
        <button ref={start} type="button" className="plain" onClick={() => setAsking(true)}>
          Delete this file
        </button>
      </p>
    );
  }
  return (
    <div
      role="group"
      aria-labelledby={question}
      className="delete"
      onKeyDown={(event) => event.key === "Escape" && cancel()}
    >
      <p id={question}>
        <strong>Delete {file.filename} for good?</strong> Everything read from it, your answers and
        every comparison with it are deleted too. This can&apos;t be undone.
      </p>
      <div className="answers">
        <button ref={keep} type="button" className="plain" onClick={cancel}>
          Keep it
        </button>
        <button type="button" className="danger" aria-disabled={busy} onClick={remove}>
          {busy ? "Deleting…" : "Delete for good"}
        </button>
      </div>
      {problem && <p role="alert">{problem}</p>}
    </div>
  );
}
