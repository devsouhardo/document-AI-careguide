"use client";

import { useEffect, useState } from "react";

import { useApi } from "@/lib/api";

const MESSAGES = {
  checking: "Checking the service…",
  up: "The service is running.",
  down: "The service can't be reached. Try again in a minute.",
};

/** Asks the API whether its database and storage answer. */
export function ApiStatus() {
  const [state, setState] = useState<keyof typeof MESSAGES>("checking");
  const api = useApi();

  useEffect(() => {
    const request = new AbortController();
    api("/ready", { signal: request.signal })
      .then((response) => setState(response.ok ? "up" : "down"))
      .catch(() => {
        if (!request.signal.aborted) setState("down");
      });
    return () => request.abort();
  }, [api]);

  return <p role="status">{MESSAGES[state]}</p>;
}
