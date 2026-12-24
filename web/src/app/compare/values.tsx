"use client";

import { cn } from "cn";
import { Check, ChevronDown } from "lucide-react";
import { Fragment, type ReactNode, useId, useState } from "react";

import {
  type ComparedInvoice,
  type Comparison,
  type InvoiceSeen,
  placeName,
  type Row,
  type Seen,
  type Side,
  SIDES,
  texts,
} from "@/lib/comparisons";
import { empty } from "@/lib/results";

import { Dot } from "../result/dot";
import { useResults } from "../result/use-results";
import { Spot } from "../spot";

interface Shared {
  of: ComparedInvoice;
  within: Comparison;
}

/** Both sides beside each other. Each value opens the page or the cell it was read from. */
export function Values({
  rows,
  grouped,
  name,
  ...shared
}: { rows: Row[]; grouped: boolean; name: string } & Shared) {
  // With many rows, the same reason is only said once.
  const groups = grouped
    ? [...Map.groupBy(rows, (row) => row.why)]
    : ([[null, rows]] as [string | null, Row[]][]);
  return (
    <table
      aria-label={`Values of ${name}`}
      // Of a fixed width, so that a page that is opened inside scrolls instead of widening it.
      className="w-full table-fixed border-collapse text-[0.9375rem]"
    >
      <thead>
        <tr>
          <td className="w-1/4" />
          {SIDES.map(([side, name]) => (
            <th
              key={side}
              scope="col"
              className="pr-3 pb-1.5 text-left align-bottom text-xs font-medium text-muted-foreground"
            >
              {name}
              <span className="block truncate font-normal" title={shared.within[side].filename}>
                {shared.within[side].filename}
              </span>
            </th>
          ))}
        </tr>
      </thead>
      {groups.map(([why, some]) => (
        <tbody key={why ?? ""}>
          {why && (
            <tr>
              <th
                colSpan={3}
                scope="rowgroup"
                className="pt-3 pb-1 text-left text-[0.8125rem] font-normal wrap-anywhere text-muted-foreground"
              >
                {why}
              </th>
            </tr>
          )}
          {some.map((row) => (
            <OneRow key={row.key} row={row} saysWhy={!grouped} {...shared} />
          ))}
        </tbody>
      ))}
    </table>
  );
}

const CELL = "py-2 pr-3 text-left align-top wrap-anywhere";

function OneRow({ row, saysWhy, ...shared }: { row: Row; saysWhy: boolean } & Shared) {
  const [open, setOpen] = useState<Record<Side, boolean>>({ left: false, right: false });
  const id = useId();
  const shown = texts(row);
  return (
    <Fragment>
      <tr className="border-t border-border">
        <th scope="row" className={cn(CELL, "text-sm font-normal text-muted-foreground")}>
          {row.name}
        </th>
        {SIDES.map(([side]) => {
          const seen = row[side];
          return (
            <td key={side} className={CELL}>
              {seen ? (
                <Value
                  seen={seen}
                  text={shown[side]}
                  differs={row.differs}
                  // Nothing was found here, but the page can still be looked at.
                  opens={Boolean(seen.place) || pagesOf(shared.of[side]).length > 0}
                  open={open[side]}
                  panel={`${id}${side}`}
                  toggle={() => setOpen({ ...open, [side]: !open[side] })}
                />
              ) : (
                <span className="text-sm text-muted-foreground">{nothing(row, shared.of, side)}</span>
              )}
            </td>
          );
        })}
      </tr>
      {saysWhy && row.why && (
        <tr>
          <td
            className="pb-2 text-[0.8125rem] wrap-anywhere text-muted-foreground"
            colSpan={3}
          >
            {row.why}
          </td>
        </tr>
      )}
      {(open.left || open.right) && (
        <tr>
          <td colSpan={3}>
            <div className="sources pb-3">
              {SIDES.map(
                ([side]) =>
                  open[side] && (
                    <Source key={side} id={`${id}${side}`} seen={row[side]} side={side} {...shared} />
                  ),
              )}
            </div>
          </td>
        </tr>
      )}
    </Fragment>
  );
}

function Value({
  seen,
  text,
  differs,
  opens,
  open,
  panel,
  toggle,
}: {
  seen: Seen;
  text: string | null;
  differs: boolean;
  opens: boolean;
  open: boolean;
  panel: string;
  toggle: () => void;
}) {
  const inside = (
    <span
      className={cn(
        "tabular-nums",
        differs && "rounded-sm bg-attention/15 px-1 font-semibold",
        text === null && "text-muted-foreground",
      )}
    >
      {text ?? empty(seen)}
    </span>
  );
  return (
    <div className="grid justify-items-start gap-0.5">
      {opens ? (
        <Opener isOpen={open} panel={panel} place={seen.place} onPress={toggle}>
          {inside}
        </Opener>
      ) : (
        inside
      )}
      <State of={seen} />
    </div>
  );
}

/** Whether a value can be relied on. A confirmed one only gets a small sign. */
export function State({ of: { status } }: { of: Seen }) {
  return (
    <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
      {status === "confirmed" ? (
        <Check aria-hidden="true" className="size-3 text-success" />
      ) : (
        <Dot />
      )}
      {status === "confirmed" ? "Confirmed" : "Not confirmed"}
    </span>
  );
}

/** A value that shows where it was read from. */
export function Opener({
  isOpen,
  panel,
  place,
  onPress,
  children,
}: {
  isOpen: boolean;
  panel: string;
  place: Seen["place"];
  onPress: () => void;
  children?: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-expanded={isOpen}
      aria-controls={isOpen ? panel : undefined}
      onClick={onPress}
      className="group/opener flex min-h-8 max-w-full flex-wrap items-center gap-x-2 rounded bg-transparent p-0 text-left text-[0.9375rem] font-normal wrap-anywhere text-foreground pointer-coarse:min-h-11"
    >
      {children}{" "}
      <span className="inline-flex items-center gap-0.5 text-[0.8125rem] text-muted-foreground underline decoration-foreground/30 underline-offset-3 group-hover/opener:text-foreground">
        {placeName(place) ?? "See the page"}
        <ChevronDown
          aria-hidden="true"
          className="size-3.5 transition-transform duration-150 group-aria-expanded/opener:rotate-180"
        />
      </span>
    </button>
  );
}

/** Why a side has nothing to show. */
function nothing(row: Row, one: ComparedInvoice, side: Side): string {
  if (one[side]) return row.field === "line_items" ? "Has lines" : "No such line";
  return one.status === "unsure" ? "Not found" : "Not in this file";
}

export function pagesOf(one: InvoiceSeen | null): number[] {
  if (!one) return [];
  const places = [one.invoice_number, one.invoice_date, one.supplier, one.total];
  const pages = places.flatMap(({ place }) => (place?.kind === "page" ? place.page : []));
  return [...new Set(pages)].sort((a, b) => a - b);
}

/** The page or the row that a value was read from. */
export function Source({
  id,
  seen,
  side,
  of,
  within,
}: { id: string; seen: Seen | null; side: Side } & Shared) {
  if (!seen) return null;
  const { document_id: documentId, filename } = within[side];
  const { place, printed } = seen;
  const spotted = { key: "", place, pages: pagesOf(of[side]), value: { printed } };
  const position = of[side]?.position;
  const name = side === "left" ? "Left" : "Right";
  return (
    <section id={id} aria-label={`${name}: ${filename}`}>
      <p className="text-[0.8125rem] wrap-anywhere text-muted-foreground">
        <strong className="font-medium text-foreground">{name}</strong> {filename}
      </p>
      {/* The rest of the row is only known to be the same while the file is. */}
      {place?.kind === "cell" && within.current && position !== undefined ? (
        <InRow spotted={spotted} documentId={documentId} position={position} />
      ) : (
        <Spot of={spotted} documentId={documentId} />
      )}
    </section>
  );
}

function InRow({
  spotted,
  documentId,
  position,
}: {
  spotted: Parameters<typeof Spot>[0]["of"];
  documentId: string;
  position: number;
}) {
  const { data, problem, reconnecting } = useResults(documentId, "");
  // Without the rest of the row, the cell alone is shown.
  if (!data && !problem && !reconnecting) return <p className="quiet">Loading the row…</p>;
  return (
    <Spot of={{ ...spotted, invoice: data?.invoices[position - 1] }} documentId={documentId} />
  );
}
