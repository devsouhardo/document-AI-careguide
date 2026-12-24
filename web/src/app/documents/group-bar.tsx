"use client";

import { Toggle } from "@base-ui/react/toggle";
import { ToggleGroup } from "@base-ui/react/toggle-group";
import { Check, CircleAlert, LoaderCircle } from "lucide-react";
import type { ReactNode } from "react";

import { Dot } from "../result/dot";
import { type Group, GROUPS } from "./groups";

const SIGNS: Record<Group, ReactNode> = {
  check: <Dot />,
  problem: <CircleAlert className="text-destructive" />,
  reading: <LoaderCircle className="animate-spin text-muted-foreground" />,
  finished: <Check className="text-success" />,
};

const TAB =
  "flex h-9 flex-none cursor-pointer items-center gap-1.5 rounded-lg bg-transparent px-3 text-[0.8125rem] font-medium whitespace-nowrap text-muted-foreground hover:text-foreground aria-pressed:bg-card aria-pressed:text-foreground aria-pressed:shadow-sheet pointer-coarse:h-11 [&_svg]:size-3.5 [&_svg]:flex-none";

/** Which files are shown. Pressing the chosen group again shows all of them. */
export function GroupBar({
  sizes,
  chosen,
  onChoose,
}: {
  sizes: Record<Group, number>;
  chosen: Group | null;
  onChoose: (group: Group | null) => void;
}) {
  const all = GROUPS.reduce((sum, { key }) => sum + sizes[key], 0);
  return (
    <ToggleGroup
      aria-label="Show only"
      value={[chosen ?? "all"]}
      onValueChange={([group]) =>
        onChoose(group === undefined || group === "all" ? null : (group as Group))
      }
      // On the smallest phones it goes on beyond the edge, and scrolls.
      className="-mx-4 flex gap-1 overflow-x-auto px-4 py-1 [scrollbar-width:none] sm:mx-0 sm:px-1"
    >
      <Toggle value="all" className={TAB}>
        All <span className="tabular-nums">{all}</span>
      </Toggle>
      {GROUPS.filter(({ key }) => sizes[key] > 0).map(({ key, name }) => (
        <Toggle key={key} value={key} className={TAB}>
          <span aria-hidden="true" className="contents">
            {SIGNS[key]}
          </span>
          {name} <span className="tabular-nums">{sizes[key]}</span>
        </Toggle>
      ))}
    </ToggleGroup>
  );
}
