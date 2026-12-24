import { cn } from "cn";
import { Check, Pause } from "lucide-react";

import { Ring } from "@/components/ring";
import {
  count,
  describe,
  type DocumentStatus,
  QUESTIONS_WAIT,
  shareRead,
  timeLeft,
} from "@/lib/documents";

/** What a sheet of paper looks like. */
const PAPER = "relative aspect-[210/297] w-full overflow-hidden rounded-md bg-card shadow-sheet";

/** How far a file is that is still being read, and that nobody has to wait here for it. */
export function Reading({ file, hasResults }: { file: DocumentStatus; hasResults: boolean }) {
  const { paused_until: paused, reading, pages } = file;
  const share = shareRead(file);
  const step = share === null ? 0 : share < 1 ? 1 : 2;
  const title = paused
    ? describe(file)
    : reading && pages.length > 0
      ? `Reading, ${reading.pages_finished} of ${count(pages.length, "page")} finished`
      : describe(file);
  const next = paused
    ? null
    : (timeLeft(reading?.seconds_left) ??
      ["Opening the file", "The first page is on its way", "Putting the invoices together"][step]);
  return (
    <section
      aria-label="Progress"
      className="grid animate-enter gap-5 rounded-2xl bg-card p-4 shadow-sheet sm:p-5"
    >
      <div className="flex items-center gap-4">
        {paused ? (
          <span className="grid size-14 flex-none place-items-center rounded-full bg-muted">
            <Pause aria-hidden="true" />
          </span>
        ) : (
          <Ring share={share} />
        )}
        <div className="min-w-0 tabular-nums">
          <p role="status" className="m-0 font-semibold wrap-anywhere">
            {title}
          </p>
          {next && <p className="m-0 text-[0.9375rem] text-muted-foreground">{next}</p>}
        </div>
      </div>
      <ol className="m-0 grid list-none grid-cols-3 gap-2 p-0 text-[0.8125rem] leading-snug">
        {["Open the file", "Read each page", "Put the invoices together"].map((name, index) => (
          <li
            key={name}
            aria-current={index === step ? "step" : undefined}
            className={cn(index === step ? "font-medium" : "text-muted-foreground")}
          >
            <span
              aria-hidden="true"
              className="mb-1.5 block h-1.5 overflow-hidden rounded-full bg-foreground/12"
            >
              <span
                className="block h-full origin-left rounded-full bg-foreground transition-transform duration-500 ease-out"
                style={{ transform: `scaleX(${index < step ? 1 : index === 1 ? (share ?? 0) : 0})` }}
              />
            </span>
            <span className="flex items-start gap-1">
              {index < step && (
                <Check aria-hidden="true" className="mt-0.5 size-3.5 flex-none text-success" />
              )}
              {name}
            </span>
          </li>
        ))}
      </ol>
      <p className="m-0 text-[0.8125rem] text-muted-foreground">
        You can close this page, and the reading goes on. <span>{QUESTIONS_WAIT}.</span>
        {hasResults && " Until then, the results below may still change."}
      </p>
    </section>
  );
}

/** What will be here, as long as no page is finished. */
export function NothingYet() {
  return (
    <div aria-hidden="true" className="grid gap-6 lg:grid-cols-2">
      <div className="rounded-xl bg-desk p-5 shadow-sheet max-lg:hidden">
        <div className={cn(PAPER, "mx-auto max-w-sm")}>
          <span className="absolute inset-x-0 top-0 h-1/3 animate-scan border-b-2 border-foreground/70 bg-linear-to-b from-transparent to-foreground/8" />
        </div>
      </div>
      <div className="grid content-start gap-4">
        {[55, 100, 100, 85, 100, 70].map((width, index) => (
          <span
            key={index}
            className="h-9 animate-pulse rounded-lg bg-foreground/6"
            style={{ width: `${width}%`, animationDelay: `${index * 120}ms` }}
          />
        ))}
      </div>
    </div>
  );
}
