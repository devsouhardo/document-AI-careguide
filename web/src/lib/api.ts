"use client";

import { useAuth } from "@clerk/react";
import { useCallback } from "react";

/** Where the API is. Fixed when the site is built, because the site is static files. */
const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Api = (path: string, init?: RequestInit) => Promise<Response>;

/** Calls the API as the signed-in person. */
export function useApi(): Api {
  const { getToken } = useAuth();
  return useCallback(
    async (path, init) => {
      const headers = new Headers(init?.headers);
      headers.set("Authorization", `Bearer ${await getToken()}`);
      return fetch(`${API_URL}${path}`, { ...init, headers });
    },
    [getToken],
  );
}
