import { type Api, ApiError } from "@/lib/api";

export interface StoredDocument {
  id: string;
  filename: string;
  status: "uploading" | "processing" | "done" | "failed";
  page_count: number | null;
  error: string | null;
  /** Set while the file waits for a daily limit to reset. */
  paused_until?: string | null;
  paused_why?: string | null;
}

interface Begun {
  filename: string;
  id: string | null;
  upload: { url: string; headers: Record<string, string> } | null;
  error: string | null;
  duplicate_of: string | null;
}

/** Where one file has got to. `sent` is a share from 0 to 1. */
export type Progress =
  | { step: "waiting" | "checking" | "canceled" }
  | { step: "sending"; sent: number }
  | { step: "reading" | "done"; document: StoredDocument }
  | { step: "failed"; message: string; canRetry: boolean };

const LOOK_AGAIN_MS = 2000;
/** A paused file can take until tomorrow, and each look keeps the database awake. */
const LOOK_AGAIN_PAUSED_MS = 30 * 60 * 1000;

/** Takes one file from the browser to finished. It never throws: `report` hears how it ends. */
export async function uploadFile(
  api: Api,
  file: File,
  report: (progress: Progress) => void,
  signal: AbortSignal,
): Promise<void> {
  try {
    report({ step: "checking" });
    const sha256 = await hash(file);
    signal.throwIfAborted();
    const [begun] = await api<Begun[]>("/documents", {
      method: "POST",
      body: JSON.stringify({ files: [{ filename: file.name, size_bytes: file.size, sha256 }] }),
      signal,
    });
    if (!begun?.upload || !begun.id) {
      const message = begun?.error ?? "Something went wrong. Try again";
      return report({ step: "failed", message, canRetry: !begun?.error });
    }

    report({ step: "sending", sent: 0 });
    await send(file, begun.upload, (sent) => report({ step: "sending", sent }), signal);
    report({ step: "checking" });
    const begins = await api<StoredDocument>(`/documents/${begun.id}/complete`, {
      method: "POST",
      signal,
    });
    const document = await finished(api, begins, signal, (document) =>
      report({ step: "reading", document }),
    );
    if (document.status === "done") return report({ step: "done", document });
    const message = document.error ?? "This file couldn't be read";
    report({ step: "failed", message, canRetry: true });
  } catch (error) {
    if (signal.aborted) return report({ step: "canceled" });
    const message = error instanceof ApiError ? error.message : "Something went wrong. Try again";
    report({ step: "failed", message, canRetry: true });
  }
}

/** Looks again and again until the file isn't being worked on any more. */
export async function finished(
  api: Api,
  document: StoredDocument,
  signal?: AbortSignal,
  waiting?: (document: StoredDocument) => void,
): Promise<StoredDocument> {
  while (document.status === "processing") {
    waiting?.(document);
    await pause(document.paused_until ? LOOK_AGAIN_PAUSED_MS : LOOK_AGAIN_MS, signal);
    document = await api<StoredDocument>(`/documents/${document.id}`, { signal });
  }
  return document;
}

async function hash(file: File): Promise<string> {
  let data: ArrayBuffer;
  try {
    data = await file.arrayBuffer();
  } catch {
    throw new ApiError("The browser can't open this file. Choose it again");
  }
  const digest = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** `fetch` can't say how much has been sent, so this uses the older request. */
function send(
  file: File,
  link: { url: string; headers: Record<string, string> },
  onSent: (share: number) => void,
  signal: AbortSignal,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    const stop = () => request.abort();
    const lost = new ApiError("The upload was interrupted. Try again");
    request.open("PUT", link.url);
    for (const [name, value] of Object.entries(link.headers)) request.setRequestHeader(name, value);
    request.upload.onprogress = (event) => onSent(event.loaded / file.size);
    // 412 means the file is already there: an earlier try arrived, but its answer didn't.
    request.onload = () =>
      request.status < 300 || request.status === 412 ? resolve() : reject(lost);
    request.onerror = () => reject(lost);
    request.onabort = () => reject(lost);
    request.onloadend = () => signal.removeEventListener("abort", stop);
    signal.addEventListener("abort", stop);
    request.send(file);
  });
}

function pause(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const stop = () => {
      clearTimeout(timer);
      reject(signal?.reason);
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", stop);
      resolve();
    }, ms);
    signal?.addEventListener("abort", stop);
  });
}
