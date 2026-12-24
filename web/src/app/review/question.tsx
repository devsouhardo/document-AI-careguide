"use client";

import Link from "next/link";
import { type KeyboardEvent, useEffect, useId, useRef, useState } from "react";

import { buttonVariants } from "@/components/ui/button";
import { QUESTIONS_WAIT } from "@/lib/documents";
import { COLUMNS, empty, entries, type Suggestion } from "@/lib/results";

import type { Item } from "./questions";
import { whichOne, wordingOf } from "./wording";

export interface Answers {
  accept: () => void;
  /** Null says that nothing is printed. */
  fix: (value: string | null) => void;
  skip: () => void;
  /** Look at one value of a joint question on its own. */
  choose: (item: Item) => void;
  /** Put an agent's value in place of this one. */
  take: (suggestion: Suggestion) => void;
  dismiss: (suggestion: Suggestion) => void;
}

/**
 * One question with its reason. It takes the focus when it appears, so that a screen reader reads
 * it, and the keys A, F and S work. The buttons do the same.
 */
export function Question({
  item,
  documentId,
  busy,
  problem,
  accept,
  fix,
  skip,
  choose,
  take,
  dismiss,
}: { item: Item; documentId: string; busy: boolean; problem: string | null } & Answers) {
  const id = useId();
  const group = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [fixing, setFixing] = useState(false);
  const [text, setText] = useState("");
  const { field, value } = item;
  const wording = item.open ? wordingOf(item) : null;
  const canFix = Boolean(value) && field !== "line_items";
  const which = whichOne(item);
  const suggestions = item.suggestions ?? [];
  // Values that this answer covers, but for which an agent suggests something else.
  const others = (item.together ?? []).filter((one) => one.suggestions?.length);

  useEffect(() => {
    // Someone who is going through "All values" when the file finishes keeps their place.
    if (document.activeElement?.closest(".everything")) return;
    group.current?.focus({ preventScroll: true });
    // The place in the file is shown together with its question, so both have to be in sight.
    const both = group.current?.parentElement;
    const top = both?.getBoundingClientRect().top ?? 0;
    if (top < 0 || top > window.innerHeight / 2) both?.scrollIntoView();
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

  const isTyping = wording?.isTyping;
  const keep = wording && (
    <button
      key="keep"
      type="button"
      className={isTyping ? "plain" : undefined}
      aria-keyshortcuts="A"
      disabled={busy}
      onClick={accept}
    >
      {wording.yes} <kbd>A</kbd>
    </button>
  );
  const type = canFix && (
    <button
      key="type"
      type="button"
      className={isTyping ? undefined : "plain"}
      aria-keyshortcuts="F"
      disabled={busy}
      onClick={begin}
    >
      {wording?.no ?? "Change it"} <kbd>F</kbd>
    </button>
  );

  return (
    <div
      ref={group}
      className="question"
      role="group"
      tabIndex={-1}
      aria-labelledby={`${id}name ${id}value`}
      aria-describedby={`${id}look ${id}why`}
      onKeyDown={keys}
    >
      {which && <p className="which">{which}</p>}
      <h2 id={`${id}name`}>{wording?.question ?? item.name}</h2>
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
      {wording && (
        <p id={`${id}look`} className="look">
          {wording.look}
        </p>
      )}
      {wording?.otherwise && (
        <p className="look">
          {wording.otherwise}
        </p>
      )}
      {wording?.onFilePage && (
        <Link
          href={`/documents?id=${documentId}`}
          className={buttonVariants({ variant: "outline", size: "sm", className: "mt-2" })}
        >
          Open the file
        </Link>
      )}
      {item.together &&
        (item.together[0]?.field === "supplier" ? (
          <Invoices items={item.together} choose={choose} />
        ) : (
          <Lines item={item} choose={choose} />
        ))}
      <div id={`${id}why`} className="why">
        {item.open ? (
          <>
            <h3>Why you’re asked</h3>
            {item.why.map((one) => (
              <p key={one}>{one}</p>
            ))}
          </>
        ) : item.settled ? (
          <p>{settled(item)}</p>
        ) : (
          <p>Not confirmed yet. {QUESTIONS_WAIT}</p>
        )}
        {suggestions.length > 0 && <p>An agent suggests something else. It is below the answers</p>}
      </div>
      {others.length > 0 && (
        <div className="suggested">
          <p>An agent suggests something else for {others.length === 1 ? "this" : "these"}:</p>
          <ul className="covers">
            {others.map((one) => (
              <li key={one.key}>
                <button type="button" className="plain" onClick={() => choose(one)}>
                  {[one.where, one.name].filter(Boolean).join(", ")}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      {problem && (
        <p id={`${id}problem`} role="alert">
          {problem}
        </p>
      )}
      {!fixing && (
        <div className="answers">
          {isTyping ? [type, keep] : [keep, type]}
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
      {!fixing &&
        suggestions.map((one) => (
          <Suggested
            key={one.id}
            one={one}
            read={item.shown}
            busy={busy}
            // The button is about to go, or can't be used while it waits.
            take={() => {
              group.current?.focus();
              take(one);
            }}
            dismiss={() => {
              group.current?.focus();
              dismiss(one);
            }}
          />
        ))}
    </div>
  );
}

function settled({ value, note }: Item): string {
  // Settled together with another invoice, which isn't the same as looked at.
  if (value?.decision?.because_of) return note ?? "";
  const agent = value?.decision?.suggested_by;
  const said = agent
    ? `You accepted what an agent with the key “${agent}” suggested`
    : "You already decided this";
  if (value?.decision) return [said, note].filter(Boolean).join(". ");
  return "Confirmed. Nothing to check here";
}

/**
 * What an agent would put here. It comes after the person's own answers and has no key of its own,
 * so nobody takes it by habit: it needs a click, or Tab to its button and Enter. The agent's words
 * are only ever text.
 */
function Suggested({
  one,
  read,
  busy,
  take,
  dismiss,
}: {
  one: Suggestion;
  read: string;
  busy: boolean;
  take: () => void;
  dismiss: () => void;
}) {
  const id = useId();
  const { value, reason, key_name: key } = one;
  return (
    <section className="suggested" aria-labelledby={id}>
      <h3 id={id}>Suggested by an agent, with your key “{key}”</h3>
      <dl>
        <dt>Read</dt>
        <dd>{read}</dd>
        <dt>Suggested</dt>
        <dd className={value === null ? "quiet" : "new"}>{value ?? "Nothing is printed"}</dd>
        <dt>Its reason</dt>
        <dd>{reason}</dd>
      </dl>
      <div className="answers">
        <button
          type="button"
          className="plain"
          aria-label={`Use this instead: ${value ?? "nothing is printed"}`}
          disabled={busy}
          onClick={take}
        >
          Use this instead
        </button>
        <button
          type="button"
          className="plain"
          aria-label="Dismiss the suggestion"
          disabled={busy}
          onClick={dismiss}
        >
          Dismiss
        </button>
      </div>
    </section>
  );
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
