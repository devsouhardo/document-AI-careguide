"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, sayWhy, useApi } from "./api";

const FIRST_RETRY_MS = 1000;
const LAST_RETRY_MS = 30_000;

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
    const control = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let retry = FIRST_RETRY_MS;
    let lost = false;

    const look = async () => {
      clearTimeout(timer);
      try {
        const answer = await api<T>(path, { signal: control.signal });
        if (control.signal.aborted) return;
        lost = false;
        retry = FIRST_RETRY_MS;
        setData(answer);
        setProblem(null);
        setReconnecting(false);
        const wait = plan.current(answer);
        if (wait !== null) timer = setTimeout(look, wait);
      } catch (error) {
        if (control.signal.aborted) return;
        if (error instanceof ApiError && !error.isTemporary) {
          setReconnecting(false);
          return setProblem(sayWhy(error));
        }
        lost = true;
        setReconnecting(true);
        timer = setTimeout(look, retry);
        retry = Math.min(retry * 2, LAST_RETRY_MS);
      }
    };
    // The browser knows first when the connection is back.
    const online = () => {
      if (lost) void look();
    };
    window.addEventListener("online", online);
    void look();
    return () => {
      control.abort();
      clearTimeout(timer);
      window.removeEventListener("online", online);
    };
  }, [api, path, times]);

  return { data, problem, reconnecting, reload };
}

/** Said beside what was last known, so that nobody takes it for the latest. */
export const RECONNECTING = "The connection was lost. Reconnecting…";
