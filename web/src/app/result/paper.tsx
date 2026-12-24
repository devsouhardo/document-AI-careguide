"use client";

import { useEffect, useRef, useState } from "react";

import type { PageProgress } from "@/lib/documents";
import type { Box } from "@/lib/results";
import { useMedia } from "@/lib/use-media";
import { usePicture } from "@/lib/use-picture";

import { Zoom, ZOOMS } from "../zoom";

/** The page as it was uploaded, with one value marked. It stays in sight beside the values. */
export function Paper({
  documentId,
  page: { page, state },
  box,
  isPicked,
  isSought,
}: {
  documentId: string;
  page: PageProgress;
  box: Box | null;
  /** On a phone, a value that was pressed is brought nearer. */
  isPicked: boolean;
  /** Whether somebody came for the marked value, so that it has to be in sight. */
  isSought: boolean;
}) {
  const isReady = state === "done" || state === "failed";
  const { picture, problem, broken } = usePicture(documentId, isReady ? page : null);
  const frame = useRef<HTMLDivElement>(null);
  const mark = useRef<HTMLDivElement>(null);
  // Beside the values, as `lg` in Tailwind.
  const isBeside = useMedia("(min-width: 64rem)");
  // Null until a person chooses.
  const [wish, setWish] = useState<number | null>(null);
  const step = wish ?? (isPicked && !isBeside ? 2 : 0);
  const shown = useRef(step);
  useEffect(() => {
    // What is only pointed at doesn't move the page.
    const isZoomed = shown.current !== step;
    shown.current = step;
    if (!(isPicked || isSought || isZoomed) || !frame.current || !mark.current) return;
    const { offsetLeft, offsetTop, offsetWidth, offsetHeight } = mark.current;
    // Only this frame moves, never the whole window.
    frame.current.scrollTo({
      left: offsetLeft + offsetWidth / 2 - frame.current.clientWidth / 2,
      top: offsetTop + offsetHeight / 2 - frame.current.clientHeight / 2,
    });
  }, [box, isPicked, isSought, step, picture]);

  const { width, height } = picture ?? { width: 210, height: 297 };
  const percent = (part: number) => `${part * 100}%`;
  return (
    <div className="sticky top-0 z-10 flex-none lg:top-20">
      <div
        ref={frame}
        role="region"
        aria-label={`Page ${page}`}
        tabIndex={0}
        className="h-[32dvh] overflow-auto rounded-xl bg-desk p-3 shadow-sheet lg:h-auto lg:max-h-[calc(100dvh-6rem)] lg:p-5"
      >
        <div
          // On a computer the whole page fits at first, unless that would make its words too small.
          className="relative mx-auto w-[calc(100%*var(--zoom))] bg-card lg:w-[calc(clamp(min(100%,30rem),(100dvh-12.5rem)*var(--shape),100%)*var(--zoom))]"
          style={
            {
              aspectRatio: `${width} / ${height}`,
              "--shape": width / height,
              "--zoom": ZOOMS[step],
            } as React.CSSProperties
          }
        >
          {picture ? (
            // The link changes every time, so there is nothing for Next.js to optimize.
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={picture.url}
              alt={`Page ${page} of the file`}
              onError={broken}
              className="block size-full bg-white dark:brightness-90"
            />
          ) : (
            <p className="m-0 p-4 text-sm text-muted-foreground" role={problem ? "alert" : undefined}>
              {problem ?? (isReady ? "Loading the page…" : "The page is shown here once it is read.")}
            </p>
          )}
          {picture && box && (
            <div
              // Drawn again for every value.
              key={`${box.left} ${box.top}`}
              ref={mark}
              className="mark"
              data-testid="mark"
              style={{
                left: percent(box.left),
                top: percent(box.top),
                width: percent(box.right - box.left),
                height: percent(box.bottom - box.top),
              }}
            />
          )}
        </div>
      </div>
      {picture && (
        <Zoom
          step={step}
          onChange={setWish}
          // In sight from the start, also when the page beside the values is higher than the window.
          className="absolute right-3 bottom-3 rounded-lg bg-card shadow-sheet lg:top-3 lg:bottom-auto"
        />
      )}
    </div>
  );
}
