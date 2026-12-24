"use client";

import { Toggle } from "@base-ui/react/toggle";
import { ToggleGroup } from "@base-ui/react/toggle-group";
import { cn } from "cn";
import { Check, CircleAlert, LoaderCircle } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import type { ReactNode } from "react";

import { type Group, GROUPS } from "./groups";

/** Yellow is where a person is needed, here and everywhere else. */
const LOOKS: Record<Group, { look: string; sign?: ReactNode }> = {
  check: { look: "bg-brand text-brand-foreground" },
  problem: { look: "bg-destructive/12 text-destructive", sign: <CircleAlert /> },
  reading: { look: "bg-foreground/8 text-foreground", sign: <LoaderCircle className="animate-spin" /> },
  finished: { look: "bg-card text-foreground", sign: <Check className="text-success" /> },
};

/** How the files are divided. Each part is as long as its share, and shows only its own files. */
export function GroupBar({
  sizes,
  chosen,
  onChoose,
}: {
  sizes: Record<Group, number>;
  chosen: Group | null;
  onChoose: (group: Group | null) => void;
}) {
  return (
    <ToggleGroup
      aria-label="Show only"
      value={chosen ? [chosen] : []}
      onValueChange={([group]) => onChoose((group as Group | undefined) ?? null)}
      // On the smallest phones it goes on beyond the edge, and scrolls.
      className="-mx-4 flex gap-1 overflow-x-auto px-4 py-1 [scrollbar-width:none] sm:mx-0 sm:px-0"
    >
      <AnimatePresence initial={false}>
        {GROUPS.filter(({ key }) => sizes[key] > 0).map(({ key, name }) => (
          <motion.div
            key={key}
            className="min-w-max basis-0"
            initial={{ flexGrow: 0, opacity: 0 }}
            animate={{ flexGrow: sizes[key], opacity: 1 }}
            exit={{ flexGrow: 0, opacity: 0 }}
            transition={{ type: "spring", duration: 0.6, bounce: 0 }}
          >
            <Toggle
              value={key}
              className={cn(
                "flex h-10 w-full cursor-pointer items-center gap-1.5 rounded-lg px-3 text-[0.8125rem] font-medium whitespace-nowrap aria-pressed:ring-2 aria-pressed:ring-foreground aria-pressed:ring-inset pointer-coarse:h-11 [&_svg]:size-3.5 [&_svg]:flex-none",
                LOOKS[key].look,
              )}
            >
              <span aria-hidden="true" className="contents">
                {LOOKS[key].sign}
              </span>
              {name} <span className="tabular-nums">{sizes[key]}</span>
            </Toggle>
          </motion.div>
        ))}
      </AnimatePresence>
    </ToggleGroup>
  );
}
