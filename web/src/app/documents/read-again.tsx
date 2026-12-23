"use client";

import { useState } from "react";

import { sayWhy, useApi } from "@/lib/api";
import { count, type DocumentStatus } from "@/lib/documents";

/** Buttons that say exactly what will be read again. Earlier results and corrections are kept. */
export function ReadAgain({ file, onStarted }: { file: DocumentStatus; onStarted: () => void }) {
  const api = useApi();
  const [fresh, setFresh] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  if (!file.can_read_again) return null;

  const start = async (what: "failed" | "all") => {
    setBusy(true);
    setProblem(null);
    try {
      const body = JSON.stringify({ what, fresh: what === "all" && fresh });
      await api(`/documents/${file.id}/reprocess`, { method: "POST", body });
      onStarted();
    } catch (error) {
      setProblem(sayWhy(error));
    } finally {
      setBusy(false);
    }
  };
  const failed = file.pages.filter((page) => page.state === "failed").map((page) => page.page);
  return (
    <section aria-label="Read again" className="again">
      {(failed.length > 0 || file.status === "failed") && (
        <button type="button" className="main" disabled={busy} onClick={() => start("failed")}>
          {retry(failed)}
        </button>
      )}
      {file.status === "done" && (
        <details>
          <summary>Read the whole file again</summary>
          <p className="quiet">
            What you corrected stays. Saved readings are used again, so this only changes something
            when Careguide itself has improved.
          </p>
          <label>
            <input
              type="checkbox"
              checked={fresh}
              onChange={(event) => setFresh(event.target.checked)}
            />{" "}
            Get fresh readings instead. This uses up today&apos;s free AI readings
          </label>
          <button type="button" className="plain" disabled={busy} onClick={() => start("all")}>
            {file.page_count === null
              ? "Read the whole file again"
              : `Read ${file.page_count === 1 ? "the page" : `all ${count(file.page_count, "page")}`} again`}
          </button>
        </details>
      )}
      {problem && <p role="alert">{problem}</p>}
    </section>
  );
}

function retry(pages: number[]): string {
  if (pages.length === 0) return "Try this file again";
  if (pages.length === 1) return `Retry page ${pages[0]}`;
  if (pages.length > 5) return `Retry the ${pages.length} failed pages`;
  return `Retry pages ${pages.slice(0, -1).join(", ")} and ${pages.at(-1)}`;
}
