"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

import { ApiError, sayWhy, useApi } from "@/lib/api";
import type { StoredDocument } from "@/lib/documents";

/** Asks once more, here in the page, and then deletes the file. */
export function DeleteFile({ file, onClose }: { file: StoredDocument; onClose: () => void }) {
  const api = useApi();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const question = useId();
  const keep = useRef<HTMLButtonElement>(null);
  useEffect(() => keep.current?.focus(), []);

  const cancel = () => {
    if (!busy) onClose();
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
