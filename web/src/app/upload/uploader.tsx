"use client";

import { cn } from "cn";
import { Plus } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { type ReactNode, useEffect, useId, useState } from "react";

import { Button, buttonVariants } from "@/components/ui/button";
import { count } from "@/lib/documents";

import { MOVES, PAPER } from "../documents/sheet";
import type { Progress } from "./upload-file";
import { type Upload, useUploads } from "./use-uploads";

const KINDS = ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv";

/** Drawn files that anyone may upload, kept in `public/samples`. */
const SAMPLES = [
  ["mixed-10-pages.pdf", "10 mixed pages"],
  ["orders-for-the-ai.pdf", "An invoice with orders for the AI"],
] as const;

/**
 * Where files are added, and the ones that are on their way. `onUploaded` hears about every file
 * that has arrived and is being read. The children are the sheets that lie beside it.
 */
export function Uploader({
  onUploaded,
  keptDays,
  isMain = true,
  isAlone = false,
  children,
}: {
  onUploaded: () => void;
  /** How long a file is kept, once the API has said so. */
  keptDays?: number;
  /** Whether adding files is the first thing to do here. */
  isMain?: boolean;
  /** Whether nothing else lies here, so that it can take all the room. */
  isAlone?: boolean;
  children?: ReactNode;
}) {
  const { uploads, add, cancel, retry } = useUploads(onUploaded);
  const [noSample, setNoSample] = useState(false);
  const over = useDropAnywhere(add);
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
      <div className="grid grid-cols-[repeat(auto-fill,minmax(min(10.5rem,44%),1fr))] gap-x-5 gap-y-8 sm:gap-x-7">
        <section
          aria-label="Upload files"
          data-over={over}
          className={cn(
            "relative col-span-2 grid content-center justify-items-center gap-2 rounded-2xl border-2 border-dashed border-foreground/15 p-5 text-center text-sm transition-colors duration-150 ease-out data-[over=true]:border-foreground data-[over=true]:bg-brand/20",
            isAlone && "col-span-full min-h-72",
          )}
        >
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
              className:
                "peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-ring",
            })}
          >
            <Plus aria-hidden="true" />
            Choose files
          </label>
          <p className="m-0 pointer-coarse:hidden">or drop them anywhere</p>
          <p className="m-0 max-w-sm text-[0.8125rem] text-balance text-muted-foreground">
            PDF, JPG, PNG, TIFF, XLSX, XLS or CSV, up to 50 MB each
          </p>
          <p className="mt-2 mb-0 max-w-sm text-[0.8125rem] text-balance text-muted-foreground">
            Don&apos;t upload private documents yet. Google&apos;s free AI reads these files, and
            people at Google may see them.
          </p>
        </section>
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
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-[0.8125rem] text-muted-foreground">
        <span>No invoice at hand? Upload one of ours:</span>
        {SAMPLES.map(([name, what]) => (
          <Button key={name} variant="outline" size="sm" onClick={() => addSample(name)}>
            {what}
          </Button>
        ))}
        {noSample && (
          <p role="alert" className="m-0 w-full text-destructive">
            The sample couldn&apos;t be loaded. Try again
          </p>
        )}
        {keptDays !== undefined && (
          <p className="m-0 w-full">
            Files are deleted for good {count(keptDays, "day")} after you upload them, with everything
            read from them.
          </p>
        )}
      </div>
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

/** A file on its way. Its sheet fills up as it is sent. */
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
    <motion.li data-step={step} {...MOVES} className="min-w-0">
      <div className={cn(PAPER, "grid place-items-center")}>
        {step === "sending" && (
          <div
            role="progressbar"
            aria-label={`Sent of ${file.name}`}
            aria-valuenow={Math.floor(progress.sent * 100)}
            className="absolute inset-0 origin-bottom bg-foreground/8 transition-transform duration-250 ease-out"
            style={{ transform: `scaleY(${progress.sent})` }}
          />
        )}
        <div className="relative">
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
      <div className="mt-3 grid gap-px text-[0.8125rem] leading-snug text-muted-foreground tabular-nums">
        <span className="truncate text-sm font-medium text-foreground" title={file.name}>
          {file.name}
        </span>
        <span role="status" className={cn(step === "failed" && "text-destructive")}>
          {words(progress)}
        </span>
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
