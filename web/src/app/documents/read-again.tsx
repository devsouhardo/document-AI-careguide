"use client";

import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { sayWhy, useApi } from "@/lib/api";
import { count, type DocumentStatus } from "@/lib/documents";

/** Has a file read again. Earlier results and corrections are kept. */
function useReadAgain(file: DocumentStatus, onStarted: () => void) {
  const api = useApi();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const start = async (what: "failed" | "all", fresh = false) => {
    setBusy(true);
    setProblem(null);
    try {
      const body = JSON.stringify({ what, fresh });
      await api(`/documents/${file.id}/reprocess`, { method: "POST", body });
      onStarted();
    } catch (error) {
      setProblem(sayWhy(error));
    } finally {
      setBusy(false);
    }
  };
  return { busy, problem, start };
}

/** One button that says exactly which pages are tried again. */
export function RetryFailed({
  file,
  className,
  onStarted,
}: {
  file: DocumentStatus;
  className?: string;
  onStarted: () => void;
}) {
  const { busy, problem, start } = useReadAgain(file, onStarted);
  const failed = file.pages.filter((page) => page.state === "failed").map((page) => page.page);
  if (!file.can_read_again || (failed.length === 0 && file.status !== "failed")) return null;
  return (
    <>
      <Button
        variant={file.to_review > 0 ? "outline" : "default"}
        className={className}
        disabled={busy}
        onClick={() => start("failed")}
      >
        {retry(failed)}
      </Button>
      {problem && (
        <p role="alert" className="m-0 basis-full max-sm:order-2">
          {problem}
        </p>
      )}
    </>
  );
}

/** Reads every page again, after saying what that changes. */
export function ReadAll({
  file,
  onClose,
  onStarted,
}: {
  file: DocumentStatus;
  onClose: () => void;
  onStarted: () => void;
}) {
  const { busy, problem, start } = useReadAgain(file, () => {
    onStarted();
    onClose();
  });
  const [fresh, setFresh] = useState(false);
  const cancel = useRef<HTMLButtonElement>(null);
  useEffect(() => cancel.current?.focus(), []);
  return (
    <section
      aria-label="Read again"
      className="grid gap-4 rounded-xl bg-card p-4 shadow-sheet"
      onKeyDown={(event) => event.key === "Escape" && !busy && onClose()}
    >
      <p className="m-0">
        What you corrected stays. Saved readings are used again, so this only changes something when
        Careguide itself has improved.
      </p>
      <label>
        <input
          type="checkbox"
          checked={fresh}
          onChange={(event) => setFresh(event.target.checked)}
        />{" "}
        Get fresh readings instead. This uses up today&apos;s free AI readings
      </label>
      <div className="flex flex-wrap gap-2">
        <Button ref={cancel} variant="outline" disabled={busy} onClick={onClose}>
          Cancel
        </Button>
        <Button disabled={busy} onClick={() => start("all", fresh)}>
          {file.page_count === null
            ? "Read the whole file again"
            : `Read ${file.page_count === 1 ? "the page" : `all ${count(file.page_count, "page")}`} again`}
        </Button>
      </div>
      {problem && (
        <p role="alert" className="m-0">
          {problem}
        </p>
      )}
    </section>
  );
}

function retry(pages: number[]): string {
  if (pages.length === 0) return "Try this file again";
  if (pages.length === 1) return `Retry page ${pages[0]}`;
  if (pages.length > 5) return `Retry the ${pages.length} failed pages`;
  return `Retry pages ${pages.slice(0, -1).join(", ")} and ${pages.at(-1)}`;
}
