import { Dot } from "./dot";

/** Beside a value that neither a check nor a person has confirmed. */
export function ToCheck() {
  return (
    <>
      {" "}
      <small className="inline-flex items-center gap-1 text-xs font-medium whitespace-nowrap text-muted-foreground">
        <Dot />
        To check
      </small>
    </>
  );
}
