"use client";

import { Dialog } from "@base-ui/react/dialog";
import { FileUp, Plus, X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

import { Button, buttonVariants } from "@/components/ui/button";
import { count } from "@/lib/documents";

const KINDS = ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv";

/** Drawn files that anyone may upload, kept in `public/samples`. */
const SAMPLES = [
  { file: "correct-invoices.pdf", what: "Correct invoices" },
  { file: "invoices-with-mistakes.pdf", what: "Invoices with mistakes" },
  { file: "mixed-10-pages.pdf", what: "10 mixed pages" },
  { file: "orders-for-the-ai.pdf", what: "An invoice that tries to trick the AI" },
];

type Add = (files: Iterable<File>) => void;

/**
 * The one way to add files. It is a button with everything about uploading behind it, or all of
 * that at once while there is nothing else to see.
 *
 * Nothing is sent before a person has had the warning in sight, so dropped files wait for a press.
 */
export function Upload({
  add,
  isOpen: isInPage,
  keptDays,
}: {
  add: Add;
  isOpen: boolean;
  /** How long a file is kept, once the API has said so. */
  keptDays?: number;
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [held, setHeld] = useState<File[]>([]);
  const isOver = useDropAnywhere((files) => {
    if (isInPage) return add(files);
    setHeld(files);
    setIsOpen(true);
  });
  const change = (open: boolean) => {
    setIsOpen(open);
    if (!open) setHeld([]);
  };
  const send: Add = (files) => {
    add(files);
    change(false);
  };
  return (
    <>
      {isOver && (
        <div
          aria-hidden="true"
          className="pointer-events-none fixed inset-3 z-50 grid place-items-center rounded-2xl border-2 border-dashed border-foreground bg-background/90 text-xl font-semibold"
        >
          Drop to upload
        </div>
      )}
      {isInPage ? (
        <div className="mx-auto w-full max-w-xl py-6 sm:py-14">
          <Panel add={add} keptDays={keptDays} />
        </div>
      ) : (
        <Dialog.Root open={isOpen} onOpenChange={change}>
          <Dialog.Trigger className={buttonVariants({ className: "h-11 rounded-xl px-4" })}>
            <Plus aria-hidden="true" className="size-4" />
            Upload
          </Dialog.Trigger>
          <Dialog.Portal>
            <Dialog.Backdrop className="fixed inset-0 z-40 bg-black/50 transition-opacity duration-150 data-ending-style:opacity-0 data-starting-style:opacity-0" />
            <Dialog.Popup className="fixed top-1/2 left-1/2 z-40 max-h-[calc(100dvh-2rem)] w-[calc(100vw-2rem)] max-w-lg -translate-1/2 overflow-y-auto rounded-2xl bg-background p-5 text-foreground shadow-sheet transition-[opacity,scale] duration-150 ease-out outline-none data-ending-style:scale-97 data-ending-style:opacity-0 data-starting-style:scale-97 data-starting-style:opacity-0 sm:p-6">
              <div className="mb-4 flex items-center justify-between">
                <Dialog.Title className="m-0 text-xl font-semibold tracking-tight">Upload</Dialog.Title>
                <Dialog.Close
                  aria-label="Close"
                  className={buttonVariants({ variant: "ghost", className: "-mr-2 w-9 px-0 pointer-coarse:w-11" })}
                >
                  <X aria-hidden="true" className="size-4" />
                </Dialog.Close>
              </div>
              {held.length > 0 ? (
                <Held files={held} send={send} keptDays={keptDays} />
              ) : (
                <Panel add={send} keptDays={keptDays} />
              )}
            </Dialog.Popup>
          </Dialog.Portal>
        </Dialog.Root>
      )}
    </>
  );
}

function Panel({ add, keptDays }: { add: Add; keptDays?: number }) {
  const [noSample, setNoSample] = useState(false);
  const inputId = useId();
  const input = useRef<HTMLInputElement>(null);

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
    <div className="grid gap-5 text-center">
      {/* All of it can be pressed. For the keyboard, the field is inside. */}
      <div
        onClick={(event) => {
          if (event.target instanceof Element && event.target.closest("label, input")) return;
          input.current?.click();
        }}
        className="grid cursor-pointer justify-items-center gap-3 rounded-2xl border-2 border-dashed border-foreground/15 px-4 py-9 transition-colors duration-150 ease-out hover:border-foreground/40 hover:bg-muted/60"
      >
        <FileUp aria-hidden="true" className="size-7 text-muted-foreground" />
        <div>
          {/* Hidden from sight, but still reached with the keyboard. */}
          <input
            ref={input}
            id={inputId}
            type="file"
            multiple
            accept={KINDS}
            className="peer sr-only"
            onChange={(event) => {
              // A copy, because emptying the field empties its list too.
              const files = [...(event.target.files ?? [])];
              // Lets the same file be chosen again.
              event.target.value = "";
              if (files.length > 0) add(files);
            }}
          />
          <label
            htmlFor={inputId}
            className={buttonVariants({
              size: "lg",
              className:
                "peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-ring",
            })}
          >
            Choose files
          </label>
        </div>
        <p className="m-0 text-sm text-muted-foreground">
          <span className="pointer-coarse:hidden">Or drop them here. </span>PDF, picture or
          spreadsheet, up to 50 MB
        </p>
      </div>
      <Warning keptDays={keptDays} />
      <div className="border-t border-border pt-4">
        <p className="mt-0 mb-2.5 text-sm text-muted-foreground">No invoice at hand? Try one of ours</p>
        <div className="flex flex-wrap justify-center gap-2">
          {SAMPLES.map(({ file, what }) => (
            <Button
              key={file}
              variant="outline"
              size="sm"
              className="h-auto min-h-8 max-w-full py-1 whitespace-normal"
              onClick={() => addSample(file)}
            >
              {what}
            </Button>
          ))}
        </div>
        {noSample && (
          <p role="alert" className="mt-3 mb-0 text-sm text-destructive">
            The sample couldn&apos;t be loaded. Try again
          </p>
        )}
      </div>
    </div>
  );
}

/** What was dropped, waiting for a press. */
function Held({ files, send, keptDays }: { files: File[]; send: Add; keptDays?: number }) {
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => button.current?.focus(), []);
  return (
    <div className="grid gap-5">
      <ul aria-label="Dropped files" className="m-0 max-h-60 list-none overflow-y-auto p-0">
        {files.map((file, index) => (
          <li key={index} className="border-b border-border py-2 wrap-anywhere">
            {file.name}
          </li>
        ))}
      </ul>
      <Warning keptDays={keptDays} />
      <Button ref={button} size="lg" onClick={() => send(files)}>
        Upload {count(files.length, "file")}
      </Button>
    </div>
  );
}

function Warning({ keptDays }: { keptDays?: number }) {
  return (
    <p className="m-0 text-sm text-balance text-muted-foreground">
      <strong className="font-semibold text-foreground">Nothing private yet.</strong> Google&apos;s
      free AI reads these files, and people at Google may see them.
      {keptDays !== undefined && ` Each is deleted for good after ${count(keptDays, "day")}.`}
    </p>
  );
}

/** Takes files that are dropped anywhere in the window. Says whether some are held over it. */
function useDropAnywhere(take: (files: File[]) => void): boolean {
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
      take([...event.dataTransfer.files]);
    };
    window.addEventListener("dragover", hold, { signal });
    window.addEventListener("dragleave", leave, { signal });
    window.addEventListener("drop", drop, { signal });
    return () => control.abort();
  }, [take]);
  return over;
}
