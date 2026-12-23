"use client";

import { useLoaded } from "@/lib/use-loaded";

export interface Sheet {
  name: string | null;
  state: "used" | "hidden" | "skipped";
  why: string | null;
  rows_used: number;
  rows_skipped: { row: number; why: string }[];
}

/** What became of each sheet of a spreadsheet, so that nothing is left out silently. */
export function Sheets({ documentId }: { documentId: string }) {
  const { data, problem } = useLoaded<Sheet[]>(`/documents/${documentId}/sheets`);
  if (problem) return <p role="alert">{problem}</p>;
  if (!data) return null;
  return (
    <ul className="sheets" aria-label="Sheets">
      {data.map((sheet, index) => (
        <li key={index}>
          {sheet.name && <strong>{sheet.name}: </strong>}
          {sheet.state === "used" ? rows(sheet.rows_used, "used") : sheet.why}
          {sheet.rows_skipped.length > 0 && (
            <details>
              <summary>{rows(sheet.rows_skipped.length, "not used")}</summary>
              <ul>
                {sheet.rows_skipped.map(({ row, why }) => (
                  <li key={row}>
                    Row {row}: {why}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </li>
      ))}
    </ul>
  );
}

function rows(count: number, what: string): string {
  return `${count} ${count === 1 ? "row" : "rows"} ${what}`;
}
