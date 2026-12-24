import type { Api } from "./api";

/** One file as the API describes it. docs/documents.md explains the parts. */
export interface StoredDocument {
  id: string;
  filename: string;
  status: "uploading" | "processing" | "done" | "failed";
  page_count: number | null;
  /** When it was uploaded. */
  created_at: string;
  error: string | null;
  /** Set while the file waits for a daily limit to reset. */
  paused_until?: string | null;
  paused_why?: string | null;
  /** Null unless a file with pages is being read, and until it has been opened. */
  reading?: {
    /** Read, or given up on. */
    pages_finished: number;
    /** An estimate from the pages so far. Null while nothing tells. */
    seconds_left: number | null;
  } | null;
  /** How many were found. Null until the whole file has been read. */
  invoices?: number | null;
  to_review: number;
  /** Within a day after this it is deleted. */
  kept_until: string;
}

export interface PageProgress {
  page: number;
  state: "waiting" | "reading" | "done" | "failed";
  outcome: "used" | "irrelevant" | "flagged" | "failed" | null;
  detail: string | null;
  /** How often it failed for the reason in `detail`. */
  attempts: number;
}

export type DocumentStatus = StoredDocument & {
  pages: PageProgress[];
  /** How often the whole file failed for the reason in `error`. */
  attempts: number;
  can_read_again: boolean;
};

/**
 * Until the whole file has been read, other pages can still settle a value, so nothing is asked
 * about any. That includes a paused file and one that is read again. `progress.to_review` in the
 * API counts by the same rule.
 */
export function isBeingRead({ status }: Pick<StoredDocument, "status">): boolean {
  return status === "processing";
}

export const QUESTIONS_WAIT = "Questions come when the whole file has been read";

export const LOOK_AGAIN_MS = 2000;
/** A paused file can take until tomorrow, and each look keeps the database awake. */
const LOOK_AGAIN_PAUSED_MS = 30 * 60 * 1000;

/** How long until one of these files can have news. Null when none is being worked on. */
export function nextLook(documents: StoredDocument[]): number | null {
  const busy = documents.filter(isBeingRead);
  if (busy.length === 0) return null;
  return busy.every((document) => document.paused_until) ? LOOK_AGAIN_PAUSED_MS : LOOK_AGAIN_MS;
}

/** Looks again and again until the file isn't being worked on any more. */
export async function finished(api: Api, document: StoredDocument): Promise<StoredDocument> {
  for (let wait = nextLook([document]); wait !== null; wait = nextLook([document])) {
    await new Promise((resolve) => setTimeout(resolve, wait));
    document = await api<StoredDocument>(`/documents/${document.id}`);
  }
  return document;
}

/** How much of a file has been read, from 0 to 1. Null while nobody knows how much there is. */
export function shareRead({ reading, page_count: pages }: StoredDocument): number | null {
  return reading && pages ? reading.pages_finished / pages : null;
}

/** An estimate, so never more exact than it is. Null when there is none. */
export function timeLeft(seconds: number | null | undefined): string | null {
  if (seconds === null || seconds === undefined) return null;
  if (seconds < 60) return "Less than a minute left";
  const minutes = Math.round(seconds / 60);
  if (minutes < 90) return `About ${count(minutes, "minute")} left`;
  return `About ${count(Math.round(minutes / 60), "hour")} left`;
}

/** Where a file has got to, in words. */
export function describe(document: StoredDocument): string {
  const { status, error, page_count: pages, paused_until: until, paused_why: why } = document;
  switch (status) {
    case "uploading":
      return "Not uploaded yet";
    case "processing":
      return until ? `Paused. ${why}. It goes on by itself after ${moment(until)}` : "Reading";
    case "failed":
      return error ?? "This file couldn't be read";
    case "done":
      if (error) return error;
      return pages === null ? "Done" : `Done, ${count(pages, "page")}`;
  }
}

/** The API gives the same answer for a file that is someone else's. */
export function noSuchFile(problem: string): string {
  return problem === "Not found" ? "There is no such file." : problem;
}

/** Nothing for the first try, so that a number means that trying again hasn't helped. */
export function tries(attempts: number): string {
  return attempts > 1 ? ` (tried ${attempts} times)` : "";
}

export function count(number: number, what: string): string {
  return `${number} ${what}${number === 1 ? "" : "s"}`;
}

/** The day in the person's own time and language, such as "31 December". */
export function day(time: string): string {
  return new Date(time).toLocaleDateString(undefined, { day: "numeric", month: "long" });
}

/** In the person's own time and language, such as "Thu 8:00 AM". */
export function moment(time: string): string {
  return new Date(time).toLocaleString(undefined, {
    weekday: "short",
    hour: "numeric",
    minute: "2-digit",
  });
}
