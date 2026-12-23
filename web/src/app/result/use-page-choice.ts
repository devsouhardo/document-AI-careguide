"use client";

import { useCallback, useState } from "react";

import { ApiError, useApi } from "@/lib/api";

import { finished, type StoredDocument } from "../upload/upload-file";

export type PageChoice = "join" | "split";

/** Changes where an invoice begins, and waits until the file has been put together again. */
export function usePageChoice(documentId: string, done: () => void) {
  const api = useApi();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const choose = useCallback(
    async (page: number, choice: PageChoice) => {
      setBusy(true);
      setProblem(null);
      try {
        const document = await api<StoredDocument>(`/documents/${documentId}/pages/${page}/start`, {
          method: "PUT",
          body: JSON.stringify({ choice }),
        });
        await finished(api, document);
        done();
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Something went wrong. Try again");
      } finally {
        setBusy(false);
      }
    },
    [api, documentId, done],
  );

  return { busy, problem, choose };
}
