"use client";

import { cn } from "cn";
import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";

import { Button, buttonVariants } from "@/components/ui/button";

import { Bar, BUSY, LAST, MOVES, ROW } from "../documents/file-row";
import type { Progress } from "./upload-file";
import type { Upload, useUploads } from "./use-uploads";

type Uploads = Pick<ReturnType<typeof useUploads>, "uploads" | "cancel" | "retry">;

/** The files that are on their way. One that has arrived leaves, and is among the others. */
export function Arriving({ uploads, cancel, retry }: Uploads) {
  return (
    <AnimatePresence>
      {uploads.length > 0 && (
        <motion.ul key="uploads" className="m-0 p-0" aria-label="Uploads" exit={{ opacity: 0 }}>
          <AnimatePresence initial={false}>
            {uploads.map((upload) => (
              <One key={upload.key} upload={upload} onCancel={cancel} onRetry={retry} />
            ))}
          </AnimatePresence>
        </motion.ul>
      )}
    </AnimatePresence>
  );
}

function One({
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
    <motion.li data-step={step} {...MOVES} className={ROW}>
      <span className="line-clamp-2 font-medium wrap-anywhere" title={file.name}>
        {file.name}
      </span>
      <div className={BUSY}>
        <span role="status" className={cn(step === "failed" && "text-destructive")}>
          {words(progress)}
        </span>
        {step === "sending" && (
          <div
            role="progressbar"
            aria-label={`Sent of ${file.name}`}
            aria-valuenow={Math.floor(progress.sent * 100)}
          >
            <Bar share={progress.sent} />
          </div>
        )}
      </div>
      <div className={LAST}>
        {canCancel && (
          <Button variant="outline" aria-label={`Cancel ${file.name}`} onClick={() => onCancel(upload.key)}>
            Cancel
          </Button>
        )}
        {canRetry && (
          <Button variant="outline" aria-label={`Retry ${file.name}`} onClick={() => onRetry(upload)}>
            Retry
          </Button>
        )}
        {step === "failed" && progress.earlier && (
          <Link
            className={buttonVariants({ variant: "outline" })}
            href={`/documents?id=${progress.earlier}`}
          >
            Open it
          </Link>
        )}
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
