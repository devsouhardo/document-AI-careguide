import type { PageProgress } from "@/lib/documents";

/** Every page that is in no invoice, and why, so that none disappears silently. Those that failed
 * are named with the progress. */
export function PageNotes({ pages, shown }: { pages: PageProgress[]; shown: Set<number> }) {
  const others = pages.filter(({ page, state, outcome }) => state === "done" && outcome !== null && !shown.has(page));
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
