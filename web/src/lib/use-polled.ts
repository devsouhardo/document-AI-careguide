"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, sayWhy, useApi } from "./api";

const FIRST_RETRY_MS = 1000;
const LAST_RETRY_MS = 30_000;

/**
 * Runs `look` until it works. It returns how long to wait before looking again, or null to stop.
 *
 * `failed` gets what to tell the person, or null when the failure is temporary, such as a lost
 * connection. Then it tries again by itself. Returns how to stop.
 */
export function keepTrying(
  look: (signal: AbortSignal) => Promise<number | null>,
  failed: (why: string | null) => void,
): () => void {
  const control = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let retry = FIRST_RETRY_MS;
  let lost = false;

  const attempt = async () => {
    clearTimeout(timer);
    try {
      const wait = await look(control.signal);
      if (control.signal.aborted) return;
      lost = false;
      retry = FIRST_RETRY_MS;
      if (wait !== null) timer = setTimeout(attempt, wait);
    } catch (error) {
      if (control.signal.aborted) return;
      if (error instanceof ApiError && !error.isTemporary) {
        lost = false;
        return failed(sayWhy(error));
      }
      lost = true;
      failed(null);
      timer = setTimeout(attempt, retry);
      retry = Math.min(retry * 2, LAST_RETRY_MS);
    }
  };
  // The browser knows first when the connection is back.
  const online = () => {
    if (lost) void attempt();
  };
  window.addEventListener("online", online);
  void attempt();
  return () => {
    control.abort();
    clearTimeout(timer);
    window.removeEventListener("online", online);
  };
}

/**
 * What the API answers at this path, fetched again for as long as there may be news.
 *
 * `nextLook` says how long to wait after an answer, or null to stop. When the connection drops, the
 * last answer stays, `reconnecting` is true, and it tries again by itself.
 */
export function usePolled<T>(path: string, nextLook: (data: T) => number | null) {
  const api = useApi();
  const [data, setData] = useState<T | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [reconnecting, setReconnecting] = useState(false);
  const [times, setTimes] = useState(0);
  const reload = useCallback(() => setTimes((before) => before + 1), []);
  const plan = useRef(nextLook);
  useEffect(() => {
    plan.current = nextLook;
  }, [nextLook]);

  useEffect(() => {
    return keepTrying(
      async (signal) => {
        const answer = await api<T>(path, { signal });
        if (signal.aborted) return null;
        setData(answer);
        setProblem(null);
        setReconnecting(false);
        return plan.current(answer);
      },
      (why) => {
        setReconnecting(why === null);
        if (why !== null) setProblem(why);
      },
    );
  }, [api, path, times]);

  return { data, problem, reconnecting, reload };
}

/** Said beside what was last known, so that nobody takes it for the latest. */
export const RECONNECTING = "The connection was lost. Reconnecting…";
