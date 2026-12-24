import { cn } from "cn";

const AROUND = 2 * Math.PI * 21;

/** How much of something is done, as a circle that closes. It turns while nobody can say. */
export function Ring({ share, className }: { share: number | null; className?: string }) {
  return (
    <span className={cn("relative grid size-14 flex-none place-items-center", className)}>
      <svg
        viewBox="0 0 48 48"
        aria-hidden="true"
        className={cn("size-full -rotate-90", share === null && "animate-spin")}
      >
        <circle cx="24" cy="24" r="21" className="fill-none stroke-foreground/12" strokeWidth="4" />
        <circle
          cx="24"
          cy="24"
          r="21"
          strokeWidth="4"
          strokeLinecap="round"
          strokeDasharray={AROUND}
          strokeDashoffset={AROUND * (1 - (share ?? 0.25))}
          className={cn(
            "fill-none stroke-foreground transition-[stroke-dashoffset] duration-500 ease-out",
            // A round end would leave a dot where nothing is done yet.
            share === 0 && "opacity-0",
          )}
        />
      </svg>
      {share !== null && (
        <span aria-hidden="true" className="absolute text-xs font-semibold tabular-nums">
          {Math.floor(share * 100)}%
        </span>
      )}
    </span>
  );
}
