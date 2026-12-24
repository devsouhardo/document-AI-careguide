"use client";

import Link from "next/link";
import { type DragEvent, useId, useState } from "react";

import { count } from "@/lib/documents";

import type { Progress } from "./upload-file";
import { type Upload, useUploads } from "./use-uploads";

const KINDS = ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv";

/** Drawn files that anyone may upload, kept in `public/samples`. */
const SAMPLES = [
  ["mixed-10-pages.pdf", "10 mixed pages"],
  ["orders-for-the-ai.pdf", "An invoice with orders for the AI"],
] as const;

/** `onUploaded` hears about every file that has arrived and is being read. */
export function Uploader({
  onUploaded,
  keptDays,
}: {
  onUploaded: () => void;
  /** How long a file is kept, once the API has said so. */
  keptDays?: number;
}) {
  const { uploads, add, cancel, retry } = useUploads(onUploaded);
  const [over, setOver] = useState(false);
  const [noSample, setNoSample] = useState(false);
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

  const drop = (event: DragEvent) => {
    event.preventDefault();
    setOver(false);
    add(event.dataTransfer.files);
  };

  return (
    <section aria-label="Upload files">
      <div
        className="drop"
        data-over={over}
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
      >
        <input
          id={inputId}
          type="file"
          multiple
          accept={KINDS}
          onChange={(event) => {
            add(event.target.files ?? []);
            // Lets the same file be chosen again.
            event.target.value = "";
          }}
        />
        <label htmlFor={inputId}>Choose files</label>
        <p>or drop them here</p>
        <p className="quiet">PDF, JPG, PNG, TIFF, XLSX, XLS or CSV, up to 50 MB each</p>
        <p className="quiet">
          Don&apos;t upload private documents yet. Google&apos;s free AI reads these files, and
          people at Google may see them.
        </p>
        <p>
          No invoice at hand? Upload one of ours:{" "}
          {SAMPLES.map(([name, what]) => (
            <button key={name} type="button" className="plain" onClick={() => addSample(name)}>
              {what}
            </button>
          ))}
        </p>
        {noSample && <p role="alert">The sample couldn&apos;t be loaded. Try again</p>}
        {keptDays !== undefined && (
          <p>
            Files are deleted for good {count(keptDays, "day")} after you upload them, with everything
            read from them.
          </p>
        )}
      </div>
      {uploads.length > 0 && (
        <ul className="files" aria-label="Uploads">
          {uploads.map((upload) => (
            <Row key={upload.key} upload={upload} onCancel={cancel} onRetry={retry} />
          ))}
        </ul>
      )}
    </section>
  );
}

function Row({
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
    <li data-step={step}>
      <span className="name" title={file.name}>
        {file.name}
      </span>
      <span className="state" role="status">
        {words(progress)}
      </span>
      {canCancel && (
        <button
          type="button"
          aria-label={`Cancel ${file.name}`}
          onClick={() => onCancel(upload.key)}
        >
          Cancel
        </button>
      )}
      {canRetry && (
        <button type="button" aria-label={`Retry ${file.name}`} onClick={() => onRetry(upload)}>
          Retry
        </button>
      )}
      {step === "failed" && progress.earlier && (
        <Link className="button" href={`/documents?id=${progress.earlier}`}>
          Open it
        </Link>
      )}
      {step === "sending" && (
        <progress aria-label={`Sent of ${file.name}`} value={progress.sent} max={1} />
      )}
    </li>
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
