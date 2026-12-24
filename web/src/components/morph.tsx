"use client";

import { TextMorph } from "torph/react";

/** A short label whose letters move into place when it changes. At rest it is ordinary text. */
export function Morph({ children, className }: { children: string; className?: string }) {
  return (
    <TextMorph as="span" duration={300} ease="cubic-bezier(0.23, 1, 0.32, 1)" className={className}>
      {children}
    </TextMorph>
  );
}
