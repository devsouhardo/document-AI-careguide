"use client";

import { useEffect, useState } from "react";

import { ApiError, useApi } from "./api";

/** What the API answers at this path, fetched when it is first needed. */
export function useLoaded<T>(path: string): { data: T | null; problem: string | null } {
  const api = useApi();
  const [data, setData] = useState<T | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    const control = new AbortController();
    api<T>(path, { signal: control.signal })
      .then(setData)
      .catch((error: unknown) => {
        if (control.signal.aborted) return;
        setProblem(error instanceof ApiError ? error.message : "Something went wrong. Try again");
      });
    return () => control.abort();
  }, [api, path]);

  return { data, problem };
}
