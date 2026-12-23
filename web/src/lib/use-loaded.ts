"use client";

import { useCallback, useEffect, useState } from "react";

import { ApiError, useApi } from "./api";

interface Loaded<T> {
  data: T | null;
  problem: string | null;
  /** Fetches it again. What is there stays until the new answer arrives. */
  reload: () => void;
  /** Puts in what the API sent back after a change. */
  replace: (data: T) => void;
}

/** What the API answers at this path, fetched when it is first needed. */
export function useLoaded<T>(path: string): Loaded<T> {
  const api = useApi();
  const [data, setData] = useState<T | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const [times, setTimes] = useState(0);
  const reload = useCallback(() => setTimes((before) => before + 1), []);

  useEffect(() => {
    const control = new AbortController();
    api<T>(path, { signal: control.signal })
      .then(setData)
      .catch((error: unknown) => {
        if (control.signal.aborted) return;
        setProblem(error instanceof ApiError ? error.message : "Something went wrong. Try again");
      });
    return () => control.abort();
  }, [api, path, times]);

  return { data, problem, reload, replace: setData };
}
