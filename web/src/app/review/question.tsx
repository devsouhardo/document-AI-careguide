"use client";

import { type KeyboardEvent, useEffect, useId, useRef, useState } from "react";

import { QUESTIONS_WAIT } from "@/lib/documents";
import { COLUMNS, empty, entries } from "@/lib/results";

import type { Item } from "./questions";

export interface Answers {
  accept: () => void;
  /** Null says that nothing is printed. */
  fix: (value: string | null) => void;
  skip: () => void;
  /** Look at one value of a joint question on its own. */
  choose: (item: Item) => void;
}

/**
 * One question with its reason. It takes the focus when it appears, so that a screen reader reads
 * it, and the keys A, F and S work. The buttons do the same.
 */
export function Question({
  item,
  busy,
  problem,
  accept,
  fix,
  skip,
  choose,
}: { item: Item; busy: boolean; problem: string | null } & Answers) {
  const id = useId();
  const group = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [fixing, setFixing] = useState(false);
  const [text, setText] = useState("");
  const { field, value, lost } = item;
  const canFix = Boolean(value) && field !== "line_items";

  useEffect(() => {
    // Someone who is going through "All values" when the file finishes keeps their place.
    if (!document.activeElement?.closest(".everything")) group.current?.focus();
  }, []);
  useEffect(() => {
    if (!fixing) return;
    input.current?.focus();
    input.current?.select();
  }, [fixing]);

  const begin = () => {
    setText(value?.value ?? value?.printed ?? "");
    setFixing(true);
  };
  const stop = () => {
    setFixing(false);
    group.current?.focus();
  };
  const keys = (event: KeyboardEvent) => {
    if (fixing) {
      if (event.key === "Escape") stop();
      return;
    }
    // A key that is held down must not answer questions nobody has seen.
    if (event.repeat) return event.preventDefault();
    if (event.ctrlKey || event.metaKey || event.altKey || busy) return;
    const key = event.key.toLowerCase();
    const act = { a: item.open ? accept : undefined, f: canFix ? begin : undefined, s: skip }[key];
    if (!act) return;
    event.preventDefault();
    act();
  };

  return (
    <div
      ref={group}
      className="question"
      role="group"
      tabIndex={-1}
      aria-labelledby={`${id}name ${id}value`}
      aria-describedby={`${id}why`}
      onKeyDown={keys}
    >
      {item.where && <p className="quiet">{item.where}</p>}
      <h2 id={`${id}name`}>{item.name}</h2>
      {fixing ? (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (!busy) fix(text);
          }}
        >
          <label htmlFor={`${id}fix`}>The right value</label>
          <input
            ref={input}
            id={`${id}fix`}
            value={text}
            autoComplete="off"
            aria-describedby={problem ? `${id}problem` : undefined}
            onChange={(event) => setText(event.target.value)}
          />
          <div className="answers">
            <button type="submit" disabled={busy}>
              Save <kbd>Enter</kbd>
            </button>
            <button type="button" className="plain" disabled={busy} onClick={() => fix(null)}>
              Nothing is printed
            </button>
            <button type="button" className="plain" onClick={stop}>
              Cancel <kbd>Esc</kbd>
            </button>
          </div>
        </form>
      ) : (
        <p id={`${id}value`} className={value?.kind === "empty" ? "value quiet" : "value"}>
          {item.shown}
        </p>
      )}
      {item.together &&
        (item.together[0]?.field === "supplier" ? (
          <Invoices items={item.together} choose={choose} />
        ) : (
          <Lines item={item} choose={choose} />
        ))}
      <div id={`${id}why`} className="why">
        {item.open ? (
          item.why.map((one) => <p key={one}>{one}</p>)
        ) : item.settled ? (
          <p>{settled(item)}</p>
        ) : (
          <p>Not confirmed yet. {QUESTIONS_WAIT}</p>
        )}
      </div>
      {problem && (
        <p id={`${id}problem`} role="alert">
          {problem}
        </p>
      )}
      {!fixing && (
        <div className="answers">
          {item.open && (
            <button type="button" aria-keyshortcuts="A" disabled={busy} onClick={accept}>
              {lost ? "Remove this note" : "Accept"} <kbd>A</kbd>
            </button>
          )}
          {canFix && (
            <button
              type="button"
              className="plain"
              aria-keyshortcuts="F"
              disabled={busy}
              onClick={begin}
            >
              Fix <kbd>F</kbd>
            </button>
          )}
          <button
            type="button"
            className="plain"
            aria-keyshortcuts="S"
            disabled={busy}
            onClick={skip}
          >
            {item.open ? "Skip" : "Go on"} <kbd>S</kbd>
          </button>
        </div>
      )}
    </div>
  );
}

function settled({ value, note }: Item): string {
  // Settled together with another invoice, which isn't the same as looked at.
  if (value?.decision?.because_of) return note ?? "";
  if (value?.decision) return ["You already decided this", note].filter(Boolean).join(". ");
  return "Confirmed. Nothing to check here";
}

/** The invoices that the answer covers. Each is a button, to look at it or fix it alone. */
function Invoices({ items, choose }: { items: Item[]; choose: (item: Item) => void }) {
  return (
    <ul className="covers" aria-label="Your answer covers">
      {items.map((item) => (
        <li key={item.key}>
          <button type="button" className="plain" onClick={() => choose(item)}>
            {item.where}
            {item.place?.kind === "page" && `, page ${item.place.page}`}
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Every line of the invoice. The values that the answer covers are buttons, to fix one alone. */
function Lines({ item, choose }: { item: Item; choose: (item: Item) => void }) {
  const lines = Array.isArray(item.invoice?.line_items) ? item.invoice.line_items : [];
  return (
    <div className="lines" role="region" aria-label="The lines" tabIndex={0}>
      <table>
        <thead>
          <tr>
            {entries(COLUMNS).map(([field, name]) => (
              <th key={field} scope="col">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {lines.map((line, index) => (
            <tr key={index}>
              {entries(COLUMNS).map(([field, name]) => {
                const one = item.together?.find(
                  (value) => value.line === index + 1 && value.field === field,
                );
                const value = line[field];
                const text = value.kind === "empty" ? empty(value) : value.value;
                return (
                  <td key={field}>
                    {one ? (
                      <button
                        type="button"
                        aria-label={`Line ${index + 1}, ${name}: ${one.shown}`}
                        onClick={() => choose(one)}
                      >
                        {text}
                      </button>
                    ) : (
                      text
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
