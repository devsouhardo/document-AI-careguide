import type { PageProgress } from "@/lib/documents";

const STATES = { waiting: "Waiting", reading: "Reading", done: "Finished", failed: "Failed" };
/** Seen at a glance. The word beside it says the same. */
const SIGNS = { waiting: "·", reading: "…", done: "✓", failed: "✕" };

/** How far each page is, and why one failed. */
export function Pages({ pages }: { pages: PageProgress[] }) {
  if (pages.length === 0) return null;
  // Once the file is done, the reason is with the other pages that are in no invoice.
  const failed = pages.filter((page) => page.state === "failed" && page.outcome === null);
  return (
    <section aria-label="Progress">
      <ol className="progress">
        {pages.map(({ page, state }) => (
          <li key={page} data-state={state}>
            <span aria-hidden="true">{SIGNS[state]}</span> Page {page}
            <small>{STATES[state]}</small>
          </li>
        ))}
      </ol>
      {failed.map(({ page, detail }) => (
        <p key={page} className="bad">
          Page {page}: {detail ?? "This page couldn’t be read"}
        </p>
      ))}
    </section>
  );
}
