"use client";

import { ZoomIn, ZoomOut } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";

import type { PageProgress } from "@/lib/documents";
import type { Box } from "@/lib/results";
import { usePicture } from "@/lib/use-picture";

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
  /** On a phone, a value that was pressed is brought closer. */
  isPicked: boolean;
  /** Whether somebody came for the marked value, so that it has to be in sight. */
  isSought: boolean;
}) {
  const isReady = state === "done" || state === "failed";
  const { picture, problem, broken } = usePicture(documentId, isReady ? page : null);
  const frame = useRef<HTMLDivElement>(null);
  const mark = useRef<HTMLDivElement>(null);
  // Null until a person chooses.
  const [wish, setWish] = useState<boolean | null>(null);
  const isNear = wish ?? isPicked;
  const isMarked = isPicked || isSought || isNear;
  useEffect(() => {
    if (!isMarked || !frame.current || !mark.current) return;
    const { offsetLeft, offsetTop, offsetWidth, offsetHeight } = mark.current;
    // Only this frame moves, never the whole window.
    frame.current.scrollTo({
      left: offsetLeft + offsetWidth / 2 - frame.current.clientWidth / 2,
      top: offsetTop + offsetHeight / 2 - frame.current.clientHeight / 2,
    });
  }, [box, isMarked, isNear, picture]);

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
        data-near={isNear}
        // On a computer the whole page fits, unless that would make its words too small.
        className="relative mx-auto w-full bg-card max-lg:data-[near=true]:w-[max(100%,44rem)] lg:w-[clamp(min(100%,30rem),(100dvh-12.5rem)*var(--shape),100%)]"
        style={{ aspectRatio: `${width} / ${height}`, "--shape": width / height } as React.CSSProperties}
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
      {/* On a computer the whole page fits anyway. */}
      {picture && (
        <Button
          variant="outline"
          aria-label={isNear ? "Show the whole width of the page" : "Make the page larger"}
          onClick={() => setWish(!isNear)}
          className="absolute right-2 bottom-2 size-11 px-0 shadow-sheet lg:hidden"
        >
          {isNear ? <ZoomOut aria-hidden="true" className="size-4" /> : <ZoomIn aria-hidden="true" className="size-4" />}
        </Button>
      )}
    </div>
  );
}
