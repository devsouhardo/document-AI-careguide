import type { StoredDocument } from "@/lib/documents";

/** What a person can do about a file, in the order in which it matters. */
export const GROUPS = [
  { key: "check", name: "To check" },
  { key: "problem", name: "Problems" },
  { key: "reading", name: "In progress" },
  { key: "finished", name: "Finished" },
] as const;

export type Group = (typeof GROUPS)[number]["key"];

/**
 * The one group that a file is in.
 *
 * A file that was read only partly is never "finished", even when nothing is asked about the rest.
 */
export function groupOf({ status, error, to_review: left }: StoredDocument): Group {
  if (status === "uploading" || status === "processing") return "reading";
  if (left > 0) return "check";
  return status === "failed" || error ? "problem" : "finished";
}

/** How many files are in each group. */
export function sizesOf(documents: StoredDocument[]): Record<Group, number> {
  const sizes = { check: 0, problem: 0, reading: 0, finished: 0 };
  for (const document of documents) sizes[groupOf(document)] += 1;
  return sizes;
}
