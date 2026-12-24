"use client";

import { cn } from "cn";
import { ZoomIn, ZoomOut } from "lucide-react";

import { Button } from "@/components/ui/button";

/** How much larger than at first a page can be shown. */
export const ZOOMS = [1, 1.5, 2, 3];

/** The two buttons for the size of a page. */
export function Zoom({
  step,
  least = 0,
  onChange,
  className,
}: {
  /** The place in `ZOOMS`. */
  step: number;
  least?: number;
  onChange: (step: number) => void;
  className?: string;
}) {
  return (
    <span className={cn("flex gap-1", className)}>
      <Button
        variant="outline"
        size="sm"
        aria-label="Make the page smaller"
        disabled={step === least}
        onClick={() => onChange(step - 1)}
      >
        <ZoomOut aria-hidden="true" className="size-4" />
      </Button>
      <Button
        variant="outline"
        size="sm"
        aria-label="Make the page larger"
        disabled={step === ZOOMS.length - 1}
        onClick={() => onChange(step + 1)}
      >
        <ZoomIn aria-hidden="true" className="size-4" />
      </Button>
    </span>
  );
}
