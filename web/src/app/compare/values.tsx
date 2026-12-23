"use client";

import { Fragment, useId, useState } from "react";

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
    <table className="values" aria-label={`Values of ${name}`}>
      <thead>
        <tr>
          <td />
          {SIDES.map(([side, name]) => (
            <th key={side} scope="col">
              {name}
              <small>{shared.within[side].filename}</small>
            </th>
          ))}
        </tr>
      </thead>
      {groups.map(([why, some]) => (
        <tbody key={why ?? ""}>
          {why && (
            <tr>
              <th className="why" colSpan={3} scope="rowgroup">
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

function OneRow({ row, saysWhy, ...shared }: { row: Row; saysWhy: boolean } & Shared) {
  const [open, setOpen] = useState<Record<Side, boolean>>({ left: false, right: false });
  const id = useId();
  const shown = texts(row);
  return (
    <Fragment>
      <tr data-differs={row.differs}>
        <th scope="row">{row.name}</th>
        {SIDES.map(([side]) => {
          const seen = row[side];
          return (
            <td key={side}>
              {seen ? (
                <Value
                  seen={seen}
                  text={shown[side]}
                  // Nothing was found here, but the page can still be looked at.
                  opens={Boolean(seen.place) || pagesOf(shared.of[side]).length > 0}
                  open={open[side]}
                  panel={`${id}${side}`}
                  toggle={() => setOpen({ ...open, [side]: !open[side] })}
                />
              ) : (
                <span className="quiet">{nothing(row, shared.of, side)}</span>
              )}
            </td>
          );
        })}
      </tr>
      {saysWhy && row.why && (
        <tr>
          <td className="why" colSpan={3}>
            {row.why}
          </td>
        </tr>
      )}
      {(open.left || open.right) && (
        <tr>
          <td colSpan={3}>
            <div className="sources">
              {SIDES.map(([side, name]) => {
                const seen = row[side];
                if (!open[side] || !seen) return null;
                return (
                  <section
                    key={side}
                    id={`${id}${side}`}
                    aria-label={`${name}: ${shared.within[side].filename}`}
                  >
                    <p>
                      <strong>{name}</strong> {shared.within[side].filename}
                    </p>
                    <Source seen={seen} side={side} {...shared} />
                  </section>
                );
              })}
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
  opens,
  open,
  panel,
  toggle,
}: {
  seen: Seen;
  text: string | null;
  opens: boolean;
  open: boolean;
  panel: string;
  toggle: () => void;
}) {
  const inside = text ?? empty(seen);
  return (
    <>
      {opens ? (
        <button
          type="button"
          className="source"
          aria-expanded={open}
          aria-controls={open ? panel : undefined}
          onClick={toggle}
        >
          <span>{inside}</span> <small>{placeName(seen.place) ?? "See the page"}</small>
        </button>
      ) : (
        <span>{inside}</span>
      )}
      <small data-status={seen.status}>
        {seen.status === "confirmed" ? "Confirmed" : "Not confirmed"}
      </small>
    </>
  );
}

/** Why a side has nothing to show. */
function nothing(row: Row, one: ComparedInvoice, side: Side): string {
  if (one[side]) return row.field === "line_items" ? "Has lines" : "No such line";
  return one.status === "unsure" ? "Not found" : "Not in this file";
}

function pagesOf(one: InvoiceSeen | null): number[] {
  if (!one) return [];
  const places = [one.invoice_number, one.invoice_date, one.supplier, one.total];
  const pages = places.flatMap(({ place }) => (place?.kind === "page" ? place.page : []));
  return [...new Set(pages)].sort((a, b) => a - b);
}

function Source({ seen, side, of, within }: { seen: Seen; side: Side } & Shared) {
  const documentId = within[side].document_id;
  const { place, printed } = seen;
  const spotted = { key: "", place, pages: pagesOf(of[side]), value: { printed } };
  const position = of[side]?.position;
  // The rest of the row is only known to be the same while the file is.
  if (place?.kind === "cell" && within.current && position !== undefined) {
    return <InRow spotted={spotted} documentId={documentId} position={position} />;
  }
  return <Spot of={spotted} documentId={documentId} />;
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
