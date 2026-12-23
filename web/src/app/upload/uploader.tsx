"use client";

import { type DragEvent, useId, useState } from "react";

import { Result } from "../result/result";
import { Sheets } from "../result/sheets";
import type { Progress } from "./upload-file";
import { type Upload, useUploads } from "./use-uploads";

const KINDS = ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv";

export function Uploader() {
  const { uploads, add, cancel, retry } = useUploads();
  const [over, setOver] = useState(false);
  const inputId = useId();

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
      </div>
      {uploads.length > 0 && (
        <ul className="files" aria-label="Your files">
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
  const [open, setOpen] = useState(false);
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
      {step === "done" && (
        <button
          type="button"
          aria-expanded={open}
          aria-label={`${open ? "Hide" : "Show"} values from ${file.name}`}
          onClick={() => setOpen(!open)}
        >
          {open ? "Hide" : "Show"} values
        </button>
      )}
      {step === "done" && open && (
        <div className="result">
          <Result documentId={progress.document.id} />
          {progress.document.page_count === null && <Sheets documentId={progress.document.id} />}
        </div>
      )}
      {step === "sending" && (
        <progress aria-label={`Sent of ${file.name}`} value={progress.sent} max={1} />
      )}
    </li>
  );
}

/** In the person's own time and language, such as "Thu 8:00 AM". */
function moment(time: string): string {
  return new Date(time).toLocaleString(undefined, {
    weekday: "short",
    hour: "numeric",
    minute: "2-digit",
  });
}

function words(progress: Progress): string {
  switch (progress.step) {
    case "waiting":
      return "Waiting";
    case "checking":
      return "Checking";
    case "sending":
      return `${Math.floor(progress.sent * 100)}% sent`;
    case "reading": {
      const { paused_until: until, paused_why: why } = progress.document;
      return until ? `Paused. ${why}. It goes on by itself after ${moment(until)}` : "Reading";
    }
    case "canceled":
      return "Canceled";
    case "failed":
      return progress.message;
    case "done": {
      const { page_count: pages, error } = progress.document;
      if (error) return error;
      return pages === null ? "Done" : `Done, ${pages} ${pages === 1 ? "page" : "pages"}`;
    }
  }
}
