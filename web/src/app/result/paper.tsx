"use client";

import { useEffect, useRef } from "react";

import type { PageProgress } from "@/lib/documents";
import type { Box } from "@/lib/results";
import { usePicture } from "@/lib/use-picture";

/** The page as it was uploaded, with one value marked. It stays in sight beside the values. */
export function Paper({
  documentId,
  page: { page, state },
  box,
  isPicked,
}: {
  documentId: string;
  page: PageProgress;
  box: Box | null;
  /** On a phone, a value that was pressed is brought closer. */
  isPicked: boolean;
}) {
  const isReady = state === "done" || state === "failed";
  const { picture, problem, broken } = usePicture(documentId, isReady ? page : null);
  const frame = useRef<HTMLDivElement>(null);
  const mark = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!isPicked || !frame.current || !mark.current) return;
    const { offsetLeft, offsetTop, offsetWidth, offsetHeight } = mark.current;
    // Only this frame moves, never the whole window.
    frame.current.scrollTo({
      left: offsetLeft + offsetWidth / 2 - frame.current.clientWidth / 2,
      top: offsetTop + offsetHeight / 2 - frame.current.clientHeight / 2,
    });
  }, [box, isPicked, picture]);

  const { width, height } = picture ?? { width: 210, height: 297 };
  const percent = (part: number) => `${part * 100}%`;
  return (
    <div
      ref={frame}
      role="region"
      aria-label={`Page ${page}`}
      tabIndex={0}
      className="relative h-[45dvh] overflow-auto rounded-xl bg-desk p-3 shadow-sheet lg:sticky lg:top-20 lg:h-auto lg:max-h-[calc(100dvh-6rem)] lg:p-5"
    >
      <div
        data-near={isPicked}
        // On a computer the whole page fits, except one as long as a till receipt.
        className="relative mx-auto w-full bg-card max-lg:data-[near=true]:w-[max(100%,44rem)] lg:w-[clamp(55%,(100dvh-8.5rem)*var(--shape),100%)]"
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
            className="mark rounded-xs bg-brand/45 outline-1 outline-offset-2 outline-[#7a5a00]/70"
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
  );
}
