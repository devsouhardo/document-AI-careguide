"use client";

import { useCallback, useEffect, useState } from "react";

import { useApi } from "@/lib/api";
import type { Invoice, Results } from "@/lib/results";
import { keepTrying } from "@/lib/use-polled";

/**
 * Every invoice of a file. The API sends at most 100 at once, so this asks until it has all. When
 * the connection drops, `reconnecting` is true, what was there stays, and it tries again by itself.
 */
export function useResults(documentId: string, version: string) {
  const api = useApi();
  const [data, setData] = useState<Results | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [reconnecting, setReconnecting] = useState(false);
  const [times, setTimes] = useState(0);
  const reload = useCallback(() => setTimes((before) => before + 1), []);

  useEffect(() => {
    return keepTrying(
      async (signal) => {
        const path = `/documents/${documentId}/results`;
        const whole = await api<Results>(path, { signal });
        for (let next = whole.next; next !== null; ) {
          const more = await api<Results>(`${path}?skip=${next}`, { signal });
          whole.invoices.push(...more.invoices);
          next = more.next;
        }
        if (signal.aborted) return null;
        setData(whole);
        setProblem(null);
        setReconnecting(false);
        return null;
      },
      (why) => {
        setReconnecting(why === null);
        if (why !== null) setProblem(why);
      },
    );
  }, [api, documentId, version, times]);

  /** Puts in the invoices that the API sent back after a change. */
  const replace = useCallback((changed: Invoice[]) => {
    setData(
      (now) =>
        now && {
          ...now,
          invoices: withChanges(now.invoices, changed),
        },
    );
  }, []);

  return { data, problem, reconnecting, reload, replace };
}

export function withChanges(invoices: Invoice[], changed: Invoice[]): Invoice[] {
  return invoices.map((one) => changed.find(({ id }) => id === one.id) ?? one);
}
