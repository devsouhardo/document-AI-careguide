"use client";

import { useAuth } from "@clerk/react";
import { useCallback } from "react";

/** Where the API is. Fixed when the site is built, because the site is static files. */
const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** Where a person's agents ask. */
export const MCP_URL = `${API_URL}/mcp`;

/** For an answer that doesn't say how long to wait. */
const PAUSE_SECONDS = 10;

/**
 * Calls the API as the signed-in person and returns its answer, or throws an `ApiError`.
 *
 * When there were too many requests, it waits as long as the API says and sends this one again. That
 * is safe for every request, because the API refuses before it does anything.
 */
export type Api = <T>(path: string, init?: RequestInit) => Promise<T>;

/** A failure whose message can be shown to the person. */
export class ApiError extends Error {
  /** `status` is null when no answer came at all. */
  constructor(
    message: string,
    readonly status: number | null = null,
  ) {
    super(message);
  }

  /** Whether the same request may well work in a moment. */
  get isTemporary(): boolean {
    return this.status === null || this.status >= 500;
  }
}

/** What to tell the person about any failure. */
export function sayWhy(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Try again";
}

function pause(seconds: number, signal?: AbortSignal | null): Promise<void> {
  return new Promise((resolve, reject) => {
    const stop = () => {
      clearTimeout(timer);
      reject(signal?.reason);
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", stop);
      resolve();
    }, seconds * 1000);
    if (signal?.aborted) stop();
    else signal?.addEventListener("abort", stop, { once: true });
  });
}

export function useApi(): Api {
  const { getToken } = useAuth();
  return useCallback(
    async (path, init) => {
      const ask = async () => {
        const headers = new Headers(init?.headers);
        // Asked for each time, because a token lasts no longer than the wait.
        headers.set("Authorization", `Bearer ${await getToken()}`);
        if (init?.body) headers.set("Content-Type", "application/json");
        try {
          return await fetch(`${API_URL}${path}`, { ...init, headers });
        } catch (error) {
          if (init?.signal?.aborted) throw error;
          throw new ApiError("The service can't be reached. Check your connection and try again");
        }
      };
      let response = await ask();
      while (response.status === 429) {
        const seconds = Number(response.headers.get("Retry-After") ?? PAUSE_SECONDS);
        await pause(Number.isFinite(seconds) ? seconds : PAUSE_SECONDS, init?.signal);
        response = await ask();
      }
      if (!response.ok) {
        const body: unknown = await response.json().catch(() => null);
        const detail = body && typeof body === "object" && "detail" in body ? body.detail : null;
        throw new ApiError(
          typeof detail === "string" ? detail : "Something went wrong. Try again",
          response.status,
        );
      }
      return response.status === 204 ? undefined : response.json();
    },
    [getToken],
  );
}
