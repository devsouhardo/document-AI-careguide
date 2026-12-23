"use client";

import { useCallback, useEffect, useState } from "react";

import { sayWhy, useApi } from "@/lib/api";

import type { Invoice, Results } from "@/lib/results";

/** Every invoice of a file. The API sends at most 100 at once, so this asks until it has all. */
export function useResults(documentId: string, version: string) {
  const api = useApi();
  const [data, setData] = useState<Results | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [times, setTimes] = useState(0);
  const reload = useCallback(() => setTimes((before) => before + 1), []);

  useEffect(() => {
    const control = new AbortController();
    const fetchAll = async () => {
      const { signal } = control;
      const path = `/documents/${documentId}/results`;
      const whole = await api<Results>(path, { signal });
      for (let next = whole.next; next !== null; ) {
        const more = await api<Results>(`${path}?skip=${next}`, { signal });
        whole.invoices.push(...more.invoices);
        next = more.next;
      }
      setData(whole);
      setProblem(null);
    };
    fetchAll().catch((error: unknown) => {
      if (!control.signal.aborted) setProblem(sayWhy(error));
    });
    return () => control.abort();
  }, [api, documentId, version, times]);

  /** Puts in an invoice as the API sent it back after a change. */
  const replace = useCallback((changed: Invoice) => {
    setData(
      (now) =>
        now && {
          ...now,
          invoices: now.invoices.map((one) => (one.id === changed.id ? changed : one)),
        },
    );
  }, []);

  return { data, problem, reload, replace };
}
