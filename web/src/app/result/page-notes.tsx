"use client";

import { useLoaded } from "@/lib/use-loaded";

export interface PageOutcome {
  page: number;
  outcome: "used" | "irrelevant" | "flagged" | "failed";
  detail: string | null;
}

/** Every page that is in no invoice, and why, so that none disappears silently. */
export function PageNotes({ documentId, shown }: { documentId: string; shown: Set<number> }) {
  const { data, problem } = useLoaded<PageOutcome[]>(`/documents/${documentId}/pages`);
  if (problem) return <p role="alert">{problem}</p>;
  const others = data?.filter(({ page }) => !shown.has(page)) ?? [];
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
