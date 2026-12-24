"use client";

import { Check, Copy as CopySign } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";

/** Puts a text on the clipboard. False when the browser doesn't allow it. */
export async function copied(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

export function Copy({
  what,
  text,
  isCopied = null,
}: {
  what: string;
  text: string;
  /** Whether it was copied already, before this was shown. Null when nobody tried. */
  isCopied?: boolean | null;
}) {
  const [done, setDone] = useState(isCopied);
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <Button
        variant="outline"
        size="sm"
        aria-label={`Copy ${what}`}
        onClick={async () => setDone(await copied(text))}
      >
        {done ? <Check aria-hidden="true" className="size-4 text-success" /> : <CopySign aria-hidden="true" className="size-4" />}
        {done ? "Copy again" : "Copy"}
      </Button>
      <span role="status" className="text-[0.8125rem] text-muted-foreground">
        {done ? "Copied" : done === false && "Your browser doesn’t allow it. Select the text instead"}
      </span>
    </div>
  );
}
