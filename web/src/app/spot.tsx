"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { useApi } from "@/lib/api";
import {
  type Box,
  COLUMNS,
  entries,
  FIELDS,
  type Invoice,
  type Place,
  type Value,
} from "@/lib/results";

type Printed = Pick<Value, "printed" | "label">;

/** A value and where to look for it. */
export interface Spotted {
  key: string;
  /** Null when nothing was found on the page. */
  place: Place | null;
  pages: number[];
  /** Gives the rest of the row in a spreadsheet. Without it, only the value's own cell is shown. */
  invoice?: Invoice;
  value?: Printed;
}

/** A value as it is in the file: the page with the spot marked, or the row with its cell. */
export function Spot({ of: item, documentId }: { of: Spotted; documentId: string }) {
  if (item.place?.kind === "cell") return <Cells item={item} place={item.place} />;
  if (item.pages.length === 0) {
    return <p className="quiet">This value isn’t in the spreadsheet, so there is no cell to show.</p>;
  }
  // A new page starts at the value's own page again.
  return <Pages key={item.key} item={item} documentId={documentId} />;
}

function Pages({ item, documentId }: { item: Spotted; documentId: string }) {
  const place = item.place?.kind === "page" ? item.place : null;
  const own = place?.page ?? item.pages[0] ?? 1;
  const [page, setPage] = useState(own);
  const box = page === own ? (place?.box ?? null) : null;
  return (
    <figure className="spot">
      <figcaption>
        <span>
          Page {page}
          {!place?.box && ". There is no exact spot for this, so here is the whole page"}
        </span>
        {item.pages.length > 1 &&
          item.pages.map((other) => (
            <button
              key={other}
              type="button"
              aria-pressed={other === page}
              aria-label={`Show page ${other}`}
              onClick={() => setPage(other)}
            >
              {other}
            </button>
          ))}
      </figcaption>
      <Picture documentId={documentId} page={page} box={box} />
    </figure>
  );
}

interface Picture {
  url: string;
  width: number;
  height: number;
}

function Picture({ documentId, page, box }: { documentId: string; page: number; box: Box | null }) {
  const { picture, problem, broken } = usePicture(documentId, page);
  const frame = useRef<HTMLDivElement>(null);
  const mark = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!frame.current || !mark.current) return;
    const { offsetLeft, offsetTop, offsetWidth, offsetHeight } = mark.current;
    // Only this frame moves, never the whole window.
    frame.current.scrollTo({
      left: offsetLeft + offsetWidth / 2 - frame.current.clientWidth / 2,
      top: offsetTop + offsetHeight / 2 - frame.current.clientHeight / 2,
    });
  }, [box, picture]);

  if (problem) return <p role="alert">{problem}</p>;
  if (!picture) {
    // As high as the page will be, so that nothing below it moves under someone's finger.
    return (
      <div className="paper" data-whole={!box}>
        <p className="quiet">Loading the page…</p>
      </div>
    );
  }
  const percent = (part: number) => `${part * 100}%`;
  return (
    <div
      ref={frame}
      className="paper"
      data-whole={!box}
      tabIndex={0}
      role="region"
      aria-label="The page. Scroll to see more"
    >
      <div style={{ aspectRatio: `${picture.width} / ${picture.height}` }}>
        {/* The link changes every time, so there is nothing for Next.js to optimize. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={picture.url} alt={`Page ${page} of the file`} onError={broken} />
        {box && (
          <div
            ref={mark}
            className="mark"
            data-testid="mark"
            style={{
              left: percent(box.left),
              top: percent(box.top),
              width: percent(box.right - box.left),
              height: percent(box.bottom - box.top),
            }}
          />
        )}
      </div>
    </div>
  );
}

/** Links that were already made, because most questions are about a page that is already open. */
const links = new Map<string, Promise<Picture>>();

function usePicture(documentId: string, page: number) {
  const api = useApi();
  const path = `/documents/${documentId}/pages/${page}/image`;
  const [found, setFound] = useState<{ path: string; picture: Picture | null }>();
  const [times, setTimes] = useState(0);

  useEffect(() => {
    let left = false;
    const link = links.get(path) ?? api<Picture>(path);
    links.set(path, link);
    link.then(
      (picture) => !left && setFound({ path, picture }),
      () => {
        links.delete(path);
        if (!left) setFound({ path, picture: null });
      },
    );
    return () => {
      left = true;
    };
  }, [api, path, times]);

  // A link works for 15 minutes. After that a new one is made, but only once.
  const broken = useCallback(() => {
    links.delete(path);
    if (times > 0) return setFound({ path, picture: null });
    setTimes(times + 1);
  }, [path, times]);

  const now = found?.path === path ? found : undefined;
  const problem = now && !now.picture ? "The picture of this page couldn’t be loaded" : null;
  return { picture: now?.picture ?? null, problem, broken };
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
