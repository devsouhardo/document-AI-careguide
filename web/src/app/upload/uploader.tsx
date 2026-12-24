"use client";

import { cn } from "cn";
import { Bot, CircleCheck, Files, FileUp, Plus, TriangleAlert } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { type ReactNode, useEffect, useId, useState } from "react";

import { Button, buttonVariants } from "@/components/ui/button";
import { count } from "@/lib/documents";

import { Bar, CARD, MOVES } from "../documents/sheet";
import type { Progress } from "./upload-file";
import { type Upload, useUploads } from "./use-uploads";

const KINDS = ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv";

/** Drawn files that anyone may upload, kept in `public/samples`. */
const SAMPLES = [
  { file: "correct-invoices.pdf", what: "Correct invoices", about: "3 invoices, nothing to check", Sign: CircleCheck, look: "text-success" },
  {
    file: "invoices-with-mistakes.pdf",
    what: "Invoices with mistakes",
    about: "A wrong total and a missing date",
    Sign: TriangleAlert,
    look: "text-attention",
  },
  { file: "mixed-10-pages.pdf", what: "10 mixed pages", about: "Scans, receipts and a letter", Sign: Files },
  {
    file: "orders-for-the-ai.pdf",
    what: "An invoice with orders for the AI",
    about: "Its text tells the AI to lie",
    Sign: Bot,
  },
];

/**
 * Where files are added, and the ones that are on their way. `onUploaded` hears about every file
 * that has arrived and is being read. The children are the files that are there already.
 */
export function Uploader({
  onUploaded,
  onDropped,
  keptDays,
  isMain = true,
  isAlone = false,
  head,
  children,
}: {
  onUploaded: () => void;
  onDropped?: () => void;
  /** How long a file is kept, once the API has said so. */
  keptDays?: number;
  /** Whether adding files is the first thing to do here. */
  isMain?: boolean;
  /** Whether nothing else lies here, so that it can take all the room. */
  isAlone?: boolean;
  /** Stands between the upload and the files. */
  head?: ReactNode;
  children?: ReactNode;
}) {
  const { uploads, add, cancel, retry } = useUploads(onUploaded);
  const [noSample, setNoSample] = useState(false);
  const over = useDropAnywhere((files) => {
    add(files);
    onDropped?.();
  });
  const inputId = useId();

  const addSample = async (name: string) => {
    setNoSample(false);
    try {
      const response = await fetch(`/samples/${name}`);
      if (!response.ok) throw new Error();
      add([new File([await response.blob()], name)]);
    } catch {
      setNoSample(true);
    }
  };

  return (
    <>
      <section
        aria-label="Upload files"
        data-over={over}
        className={cn(
          "relative rounded-2xl border-2 border-dashed border-foreground/15 text-sm transition-colors duration-150 ease-out data-[over=true]:border-foreground data-[over=true]:bg-muted",
          isAlone
            ? "grid justify-items-center gap-3 px-5 py-12 text-center"
            : "flex flex-wrap items-center gap-x-5 gap-y-3 p-4",
        )}
      >
        {isAlone && (
          <span
            aria-hidden="true"
            className="grid size-14 place-items-center rounded-2xl bg-card shadow-sheet"
          >
            <FileUp className="size-6" />
          </span>
        )}
        <div className={cn("flex items-center gap-3", isAlone && "flex-col")}>
          {/* Hidden from sight, but still reached with the keyboard. */}
          <input
            id={inputId}
            type="file"
            multiple
            accept={KINDS}
            className="peer sr-only"
            onChange={(event) => {
              add(event.target.files ?? []);
              // Lets the same file be chosen again.
              event.target.value = "";
            }}
          />
          <label
            htmlFor={inputId}
            className={buttonVariants({
              variant: isMain ? "default" : "outline",
              size: isAlone ? "lg" : "default",
              className:
                "peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-ring",
            })}
          >
            <Plus aria-hidden="true" />
            Choose files
          </label>
          <p className="m-0 pointer-coarse:hidden">or drop them anywhere</p>
        </div>
        <div
          className={cn(
            "grid min-w-0 gap-0.5 text-[0.8125rem] text-muted-foreground",
            isAlone ? "max-w-md text-balance" : "flex-1 basis-80",
          )}
        >
          <p className="m-0">PDF, JPG, PNG, TIFF, XLSX, XLS or CSV, up to 50 MB each</p>
          <p className="m-0">
            Don&apos;t upload private documents yet. Google&apos;s free AI reads these files, and
            people at Google may see them.
          </p>
        </div>
      </section>
      {isAlone ? (
        <section aria-labelledby={`${inputId}ours`}>
          <h2 id={`${inputId}ours`} className="mt-0 mb-3 text-base font-semibold">
            No invoice at hand? Upload one of ours
          </h2>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {SAMPLES.map(({ file, what, about, Sign, look = "text-muted-foreground" }) => (
              <button
                key={file}
                type="button"
                aria-label={what}
                onClick={() => addSample(file)}
                className="flex items-start gap-3 rounded-xl border border-border bg-card p-4 text-left text-foreground transition-colors duration-150 hover:border-foreground/40 hover:bg-muted"
              >
                <Sign aria-hidden="true" className={cn("size-5 flex-none", look)} />
                <span>
                  <span className="block font-medium">{what}</span>
                  <span className="block text-[0.8125rem] font-normal text-muted-foreground">
                    {about}
                  </span>
                </span>
              </button>
            ))}
          </div>
        </section>
      ) : (
        <div className="-mt-3 items-center gap-3 sm:flex text-[0.8125rem] text-muted-foreground">
          <span>No invoice at hand? Upload one of ours:</span>
          {/* On a phone they go on beyond the edge, so that the files aren't pushed far down. */}
          <div className="-mx-4 flex gap-2 overflow-x-auto px-4 py-1 [scrollbar-width:none] sm:mx-0 sm:flex-wrap sm:px-0">
            {SAMPLES.map(({ file, what, Sign, look = "text-muted-foreground" }) => (
              <Button key={file} variant="outline" size="sm" onClick={() => addSample(file)}>
                <Sign aria-hidden="true" className={cn("size-4", look)} />
                {what}
              </Button>
            ))}
          </div>
        </div>
      )}
      {noSample && (
        <p role="alert" className="m-0 text-sm text-destructive">
          The sample couldn&apos;t be loaded. Try again
        </p>
      )}
      {head}
      <div className="grid grid-cols-[repeat(auto-fill,minmax(min(20rem,100%),1fr))] gap-4 empty:hidden">
        <AnimatePresence>
          {uploads.length > 0 && (
            <motion.ul key="uploads" className="contents" aria-label="Uploads" exit={{ opacity: 0 }}>
              <AnimatePresence initial={false}>
                {uploads.map((upload) => (
                  <Arriving key={upload.key} upload={upload} onCancel={cancel} onRetry={retry} />
                ))}
              </AnimatePresence>
            </motion.ul>
          )}
        </AnimatePresence>
        {children}
      </div>
      {keptDays !== undefined && (
        <p className="m-0 text-[0.8125rem] text-muted-foreground">
          Files are deleted for good {count(keptDays, "day")} after you upload them, with everything
          read from them.
        </p>
      )}
    </>
  );
}

/** Takes files that are dropped anywhere in the window. Says whether some are held over it. */
function useDropAnywhere(add: (files: Iterable<File>) => void): boolean {
  const [over, setOver] = useState(false);
  useEffect(() => {
    const control = new AbortController();
    const { signal } = control;
    const hold = (event: DragEvent) => {
      // Text or a link that is dragged around is none of our business.
      if (!event.dataTransfer?.types.includes("Files")) return;
      event.preventDefault();
      setOver(true);
    };
    const leave = (event: DragEvent) => {
      // It also leaves every element on the way. Only outside the window is there no other one.
      if (!event.relatedTarget) setOver(false);
    };
    const drop = (event: DragEvent) => {
      setOver(false);
      if (!event.dataTransfer?.files.length) return;
      event.preventDefault();
      add(event.dataTransfer.files);
    };
    window.addEventListener("dragover", hold, { signal });
    window.addEventListener("dragleave", leave, { signal });
    window.addEventListener("drop", drop, { signal });
    return () => control.abort();
  }, [add]);
  return over;
}

/** A file on its way. */
function Arriving({
  upload,
  onCancel,
  onRetry,
}: {
  upload: Upload;
  onCancel: (key: number) => void;
  onRetry: (upload: Upload) => void;
}) {
  const { file, progress } = upload;
  const { step } = progress;
  const canCancel = step === "waiting" || step === "checking" || step === "sending";
  const canRetry = step === "canceled" || (step === "failed" && progress.canRetry);

  return (
    <motion.li data-step={step} {...MOVES} className={CARD}>
      <span
        aria-hidden="true"
        className="grid w-18 flex-none place-items-center self-stretch rounded-md bg-muted text-muted-foreground"
      >
        <FileUp className="size-5" />
      </span>
      <div className="grid min-w-0 flex-1 content-start justify-items-start gap-0.5 text-[0.8125rem] leading-snug text-muted-foreground tabular-nums">
        <span
          className="line-clamp-2 text-[0.9375rem] font-medium wrap-anywhere text-foreground"
          title={file.name}
        >
          {file.name}
        </span>
        <span role="status" className={cn(step === "failed" && "text-destructive")}>
          {words(progress)}
        </span>
        {step === "sending" && (
          <div
            role="progressbar"
            aria-label={`Sent of ${file.name}`}
            aria-valuenow={Math.floor(progress.sent * 100)}
            className="w-full"
          >
            <Bar share={progress.sent} />
          </div>
        )}
        <div className="mt-2 empty:hidden">
          {canCancel && (
            <Button
              variant="outline"
              size="sm"
              aria-label={`Cancel ${file.name}`}
              onClick={() => onCancel(upload.key)}
            >
              Cancel
            </Button>
          )}
          {canRetry && (
            <Button
              variant="outline"
              size="sm"
              aria-label={`Retry ${file.name}`}
              onClick={() => onRetry(upload)}
            >
              Retry
            </Button>
          )}
          {step === "failed" && progress.earlier && (
            <Link
              className={buttonVariants({ variant: "outline", size: "sm" })}
              href={`/documents?id=${progress.earlier}`}
            >
              Open it
            </Link>
          )}
        </div>
      </div>
    </motion.li>
  );
}

function words(progress: Progress): string {
  switch (progress.step) {
    case "waiting":
      return "Waiting";
    case "checking":
      return "Checking";
    case "sending":
      return `${Math.floor(progress.sent * 100)}% sent`;
    case "canceled":
      return "Canceled";
    case "failed":
      return progress.message;
    case "uploaded":
      return "Uploaded";
  }
}
