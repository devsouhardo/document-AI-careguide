"use client";

import { useAuth } from "@clerk/react";
import { useCallback } from "react";

/** Where the API is. Fixed when the site is built, because the site is static files. */
const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** Where a person's agents ask. */
export const MCP_URL = `${API_URL}/mcp`;

/** Calls the API as the signed-in person and returns its answer, or throws an `ApiError`. */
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

export function useApi(): Api {
  const { getToken } = useAuth();
  return useCallback(
    async (path, init) => {
      const headers = new Headers(init?.headers);
      headers.set("Authorization", `Bearer ${await getToken()}`);
      if (init?.body) headers.set("Content-Type", "application/json");
      let response: Response;
      try {
        response = await fetch(`${API_URL}${path}`, { ...init, headers });
      } catch (error) {
        if (init?.signal?.aborted) throw error;
        throw new ApiError("The service can't be reached. Check your connection and try again");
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
