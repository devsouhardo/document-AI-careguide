"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { useApi } from "@/lib/api";

import { type Progress, uploadFile } from "./upload-file";

export interface Upload {
  key: number;
  file: File;
  progress: Progress;
}

/** Enough to be quick, few enough that hashing large files doesn't fill the browser's memory. */
const AT_ONCE = 5;

/** Keeps a list of files, each uploading on its own. One that has arrived leaves the list. */
export function useUploads(onUploaded: () => void) {
  const api = useApi();
  const [uploads, setUploads] = useState<Upload[]>([]);
  const running = useRef(new Map<number, AbortController>());
  const waiting = useRef<Upload[]>([]);
  const nextKey = useRef(1);

  const report = useCallback(
    (key: number, progress: Progress) => {
      if (progress.step === "uploaded") {
        setUploads((all) => all.filter((one) => one.key !== key));
        return onUploaded();
      }
      setUploads((all) => all.map((one) => (one.key === key ? { ...one, progress } : one)));
    },
    [onUploaded],
  );

  const startNext = useCallback(() => {
    const next = () => {
      while (running.current.size < AT_ONCE) {
        const upload = waiting.current.shift();
        if (!upload) return;
        const { key, file } = upload;
        const control = new AbortController();
        running.current.set(key, control);
        void uploadFile(api, file, (progress) => report(key, progress), control.signal).then(() => {
          running.current.delete(key);
          next();
        });
      }
    };
    next();
  }, [api, report]);

  const add = useCallback(
    (files: Iterable<File>) => {
      const added = Array.from(files, (file): Upload => {
        return { key: nextKey.current++, file, progress: { step: "waiting" } };
      });
      waiting.current.push(...added);
      setUploads((all) => [...all, ...added]);
      startNext();
    },
    [startNext],
  );

  const cancel = useCallback(
    (key: number) => {
      waiting.current = waiting.current.filter((one) => one.key !== key);
      const control = running.current.get(key);
      if (control) control.abort();
      else report(key, { step: "canceled" });
    },
    [report],
  );

  const retry = useCallback(
    (upload: Upload) => {
      report(upload.key, { step: "waiting" });
      waiting.current.push(upload);
      startNext();
    },
    [report, startNext],
  );

  useEffect(() => {
    const controls = running.current;
    return () => controls.forEach((control) => control.abort());
  }, []);

  return { uploads, add, cancel, retry };
}
