"use client";

import { ZoomIn, ZoomOut } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";

import {
  type Box,
  COLUMNS,
  entries,
  FIELDS,
  type Invoice,
  type Place,
  type Value,
} from "@/lib/results";
import { usePicture } from "@/lib/use-picture";

type Printed = Pick<Value, "printed" | "label">;

/** A value and where to look for it. */
export interface Spotted {
  key: string;
  /** Null when nothing was found on the page. */
  place: Place | null;
  pages: number[];
  /** The part of the page to look in, when there is no spot. */
  area?: Place | null;
  /** Whether the spot is several lines, and not one value. */
  isGroup?: boolean;
  /** Gives the rest of the row in a spreadsheet. Without it, only the value's own cell is shown. */
  invoice?: Invoice;
  value?: Printed;
}

/** A value as it is in the file: the page with the spot marked, or the row with its cell. */
export function Spot({
  of: item,
  documentId,
  canZoom = false,
}: {
  of: Spotted;
  documentId: string;
  canZoom?: boolean;
}) {
  if (item.place?.kind === "cell") return <Cells item={item} place={item.place} />;
  if (item.pages.length === 0) {
    return <p className="quiet">This value isn’t in the spreadsheet, so there is no cell to show.</p>;
  }
  // A new page starts at the value's own page again.
  return <Pages key={item.key} item={item} documentId={documentId} canZoom={canZoom} />;
}

const ZOOMS = [1, 1.5, 2, 3];
/** A step before the first one, where that shows a part of the page: all of its width. */
const FIT = -1;
/** How wide a page is at least drawn beside the question, in pixels. As in pages.css. */
const LEAST = 768;

function Pages({
  item,
  documentId,
  canZoom,
}: {
  item: Spotted;
  documentId: string;
  canZoom: boolean;
}) {
  const place = item.place?.kind === "page" ? item.place : null;
  const own = place?.page ?? item.pages[0] ?? 1;
  // What was chosen here, until another place is asked for.
  const [chosen, setChosen] = useState({ page: own, own });
  const page = chosen.own === own ? chosen.page : own;
  const box = page === own ? (place?.box ?? null) : null;
  const area = page === own && item.area?.kind === "page" ? item.area.box : null;
  const [zoom, setZoom] = useState(0);
  const figure = useRef<HTMLElement>(null);
  const [isCropped, setIsCropped] = useState(false);
  const start = near(box ?? area, Boolean(item.isGroup) || !box);
  useEffect(() => {
    const look = () => {
      const isBeside = window.matchMedia("(min-width: 60rem)").matches;
      const width = figure.current?.clientWidth ?? LEAST;
      setIsCropped(isBeside ? width < LEAST : start > 1);
    };
    look();
    window.addEventListener("resize", look);
    return () => window.removeEventListener("resize", look);
  }, [start]);
  const least = canZoom && isCropped && (box || area) ? FIT : 0;
  const step = Math.max(zoom, least);
  return (
    <figure ref={figure} className="spot">
      <figcaption>
        <span className="min-w-0 max-sm:flex-1">
          Page {page}
          {!place?.box &&
            (area
              ? ". There is no exact spot for this. This invoice is framed"
              : ". There is no exact spot for this, so here is the whole page")}
        </span>
        {item.pages.length > 1 &&
          item.pages.map((other) => (
            <button
              key={other}
              type="button"
              aria-pressed={other === page}
              aria-label={`Show page ${other}`}
              onClick={() => setChosen({ page: other, own })}
            >
              {other}
            </button>
          ))}
        {canZoom && (
          <span className="ml-auto flex gap-1">
            <Button
              variant="outline"
              size="sm"
              aria-label="Make the page smaller"
              disabled={step === least}
              onClick={() => setZoom(step - 1)}
            >
              <ZoomOut aria-hidden="true" className="size-4" />
            </Button>
            <Button
              variant="outline"
              size="sm"
              aria-label="Make the page larger"
              disabled={step === ZOOMS.length - 1}
              onClick={() => setZoom(step + 1)}
            >
              <ZoomIn aria-hidden="true" className="size-4" />
            </Button>
          </span>
        )}
      </figcaption>
      <Picture
        documentId={documentId}
        page={page}
        box={box}
        area={area}
        near={start}
        zoom={ZOOMS[step] ?? 1}
        isFit={step === FIT}
      />
    </figure>
  );
}

function Picture({
  documentId,
  page,
  box,
  area,
  near,
  zoom,
  isFit,
}: {
  documentId: string;
  page: number;
  box: Box | null;
  area: Box | null;
  near: number;
  zoom: number;
  isFit: boolean;
}) {
  const { picture, problem, broken } = usePicture(documentId, page);
  const part = box ?? area;
  const frame = useRef<HTMLDivElement>(null);
  const mark = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!frame.current || !mark.current) return;
    const { offsetLeft, offsetTop, offsetWidth, offsetHeight } = mark.current;
    // Only this frame moves, never the whole window.
    frame.current.scrollTo({
      left: offsetLeft + offsetWidth / 2 - frame.current.clientWidth / 2,
      // An invoice is read from its top.
      top: box ? offsetTop + offsetHeight / 2 - frame.current.clientHeight / 2 : offsetTop - 24,
    });
  }, [box, area, zoom, isFit, picture]);

  if (problem) return <p role="alert">{problem}</p>;
  if (!picture) {
    // As high as the page will be, so that nothing below it moves under someone's finger.
    return (
      <div className="paper" data-whole={!box}>
        <p className="quiet">Loading the page…</p>
      </div>
    );
  }
  return (
    <div
      ref={frame}
      className="paper"
      data-whole={!box}
      data-fit={isFit}
      tabIndex={0}
      role="region"
      aria-label="The page. Scroll to see more"
    >
      <div
        style={
          {
            aspectRatio: `${picture.width} / ${picture.height}`,
            "--zoom": zoom,
            "--near": near,
            // How wide the page is when this part of it is as high as 1.
            "--tall": part ? picture.width / picture.height / (part.bottom - part.top || 1) : 1,
          } as React.CSSProperties
        }
      >
        {/* The link changes every time, so there is nothing for Next.js to optimize. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={picture.url} alt={`Page ${page} of the file`} onError={broken} className="dark:brightness-90" />
        {!box && area && <div ref={mark} className="area" data-testid="area" style={at(area)} />}
        {box && (
          <div
            // Drawn again for every question, also on the same page.
            key={`${box.left} ${box.top}`}
            ref={mark}
            className="mark"
            data-testid="mark"
            style={at(box)}
          />
        )}
      </div>
    </div>
  );
}

/**
 * How much larger than the screen a phone shows the page at first. Several lines fill the width. One
 * value is as large as it takes to read it, with as much around it as there is room for.
 */
function near(part: Box | null, isGroup: boolean): number {
  if (!part) return 1;
  const [large, most] = isGroup
    ? [0.85 / (part.right - part.left), 2.25]
    : [0.0177 / (part.bottom - part.top), 1.75];
  return Math.min(Math.max(large, 1), most);
}

function at({ left, top, right, bottom }: Box) {
  const percent = (part: number) => `${part * 100}%`;
  return {
    left: percent(left),
    top: percent(top),
    width: percent(right - left),
    height: percent(bottom - top),
  };
}

/** The row the value is in, with its cell marked. */
function Cells({
  item,
  place,
}: {
  item: Spotted;
  place: { sheet: string | null; cell: string };
}) {
  const row = place.cell.replace(/^[A-Z]+/, "");
  const alone = item.value ? [{ column: place.cell.replace(/\d+$/, ""), value: item.value }] : [];
  const beside = item.invoice ? inRow(item.invoice, place.sheet, row) : alone;
  const frame = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const cell = frame.current?.querySelector<HTMLElement>("[data-marked=true]");
    if (!frame.current || !cell) return;
    frame.current.scrollTo({
      left: cell.offsetLeft + cell.offsetWidth / 2 - frame.current.clientWidth / 2,
    });
  }, [item.invoice, place.cell]);
  return (
    <figure className="spot">
      <figcaption>
        {place.sheet !== null && `Sheet “${place.sheet}”, `}cell {place.cell}
      </figcaption>
      <div ref={frame} className="cells" role="region" aria-label={`Row ${row}`} tabIndex={0}>
        <table>
          <thead>
            <tr>
              <td />
              {beside.map(({ column, value }) => (
                <th key={column} scope="col">
                  {column}
                  <small>{value.label}</small>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">{row}</th>
              {beside.map(({ column, value }) => (
                <td key={column} data-marked={`${column}${row}` === place.cell}>
                  {value.printed}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
    </figure>
  );
}

function inRow(invoice: Invoice, sheet: string | null, row: string) {
  const values: Value[] = entries(FIELDS).map(([field]) => invoice[field]);
  if (Array.isArray(invoice.line_items)) {
    values.push(...invoice.line_items.flatMap((line) => entries(COLUMNS).map(([one]) => line[one])));
  }
  const found = new Map<string, Value>();
  for (const value of values) {
    if (value.place?.kind !== "cell" || value.place.sheet !== sheet) continue;
    const [, column, number] = /^([A-Z]+)(\d+)$/.exec(value.place.cell) ?? [];
    if (column && number === row) found.set(column, value);
  }
  return [...found]
    .map(([column, value]) => ({ column, value }))
    .sort((a, b) => a.column.length - b.column.length || a.column.localeCompare(b.column));
}
