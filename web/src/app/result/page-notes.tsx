"use client";

import { useLoaded } from "@/lib/use-loaded";

export interface PageProgress {
  page: number;
  state: "waiting" | "reading" | "done" | "failed";
  outcome: "used" | "irrelevant" | "flagged" | "failed" | null;
  detail: string | null;
}

/** Every page that is in no invoice, and why, so that none disappears silently. */
export function PageNotes({ documentId, shown }: { documentId: string; shown: Set<number> }) {
  const { data, problem } = useLoaded<{ pages: PageProgress[] }>(
    `/documents/${documentId}/status`,
  );
  if (problem) return <p role="alert">{problem}</p>;
  const others = data?.pages.filter(({ page }) => !shown.has(page)) ?? [];
  if (others.length === 0) return null;
  return (
    <ul className="sheets" aria-label="Pages without an invoice">
      {others.map(({ page, outcome, detail }) => (
        <li key={page}>
          <strong>Page {page}: </strong>
          <span className={outcome === "irrelevant" ? undefined : "bad"}>{detail}</span>
        </li>
      ))}
    </ul>
  );
}
