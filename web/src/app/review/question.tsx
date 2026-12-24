"use client";

import { cn } from "cn";
import Link from "next/link";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";

import { buttonVariants } from "@/components/ui/button";
import { QUESTIONS_WAIT } from "@/lib/documents";
import { bringInSight } from "@/lib/in-sight";
import { COLUMNS, empty, entries, type Suggestion } from "@/lib/results";

import type { Item } from "./questions";
import { HOW, thingOf, whichOne, wordingOf } from "./wording";

export interface Answers {
  accept: () => void;
  /** Null says that nothing is printed. */
  fix: (value: string | null) => void;
  skip: () => void;
  /** Go back to the one before. Null when there is none. */
  previous: (() => void) | null;
  /** Ask about one value of a joint question on its own. */
  choose: (item: Item) => void;
  /** Put an agent's value in place of this one. */
  take: (suggestion: Suggestion) => void;
  dismiss: (suggestion: Suggestion) => void;
}

/**
 * One question with its reason. It takes the focus when it appears, so that a screen reader reads
 * it, and the keys Y, E, S and P work. The buttons do the same, and stay at the same place.
 */
export function Question({
  item,
  documentId,
  busy,
  problem,
  accept,
  fix,
  skip,
  previous,
  isInside,
  isRefused,
  looked,
  look: show,
  choose,
  take,
  dismiss,
}: {
  item: Item;
  documentId: string;
  busy: boolean;
  problem: string | null;
  /** Whether `previous` leads back to the joint question that this value is part of. */
  isInside: boolean;
  /** Whether it was said that this isn't right. Then only the right value is asked for. */
  isRefused: boolean;
  /** The invoice of a joint question whose page is shown. */
  looked: Item | null;
  look: (item: Item) => void;
} & Answers) {
  const id = useId();
  const group = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [fixing, setFixing] = useState(isRefused);
  const [text, setText] = useState(isRefused ? typed(item) : "");
  const { field, value } = item;
  const wording = item.open ? wordingOf(item) : null;
  const canFix = Boolean(value) && field !== "line_items";
  // What is shown then says how many there are, and the values are below.
  const isLines = item.together !== undefined && item.together[0]?.field !== "supplier";
  const which = whichOne(item);
  const suggestions = item.suggestions ?? [];
  // Values that this answer covers, but for which an agent suggests something else.
  const others = (item.together ?? []).filter((one) => one.suggestions?.length);

  useEffect(() => {
    // Someone who is going through "All values" when the file finishes keeps their place.
    if (document.activeElement?.closest(".everything")) return;
    group.current?.focus({ preventScroll: true });
    // The place in the file is shown together with its question, so both have to be in sight.
    const both = group.current?.closest(".review");
    const top = both?.getBoundingClientRect().top ?? 0;
    if (top < 0 || top > window.innerHeight / 2) both?.scrollIntoView();
  }, []);
  useEffect(() => {
    if (!fixing) return;
    input.current?.focus();
    input.current?.select();
  }, [fixing]);

  const begin = () => {
    setText(typed(item));
    setFixing(true);
  };
  const stop = () => {
    // Somebody who takes a no back is where they said it.
    if (isRefused && previous) return previous();
    setFixing(false);
    group.current?.focus();
  };
  const isNothing = value?.kind === "empty" && value.reason === "not_printed";
  // Also works after the page was scrolled or another one was chosen, but not in the list below.
  const keys = (event: KeyboardEvent) => {
    const at = event.target instanceof Element ? event.target : null;
    if (at !== document.body && !group.current?.closest(".review")?.contains(at)) return;
    if (fixing) {
      if (event.key === "Escape") stop();
      return;
    }
    // A key that is held down must not answer questions nobody has seen.
    if (event.repeat) return event.preventDefault();
    if (event.ctrlKey || event.metaKey || event.altKey || busy) return;
    const key = event.key.toLowerCase();
    const act = {
      y: item.open ? accept : undefined,
      e: canFix ? begin : looked ? () => choose(looked) : undefined,
      s: skip,
      p: previous ?? undefined,
      // Never an answer, only a way on. A button takes it for itself.
      enter: item.open || at?.closest("button, a, summary") ? undefined : skip,
    }[key];
    if (!act) return;
    event.preventDefault();
    act();
  };
  // At once: a key that is pressed the moment the question appears must not get lost.
  useLayoutEffect(() => {
    document.addEventListener("keydown", keys);
    return () => document.removeEventListener("keydown", keys);
  });

  const isTyping = wording?.isTyping;
  const keep = wording && (
    <button
      key="keep"
      type="button"
      className={isTyping ? "plain" : undefined}
      aria-keyshortcuts="Y"
      disabled={busy}
      onClick={accept}
    >
      {wording.yes} <kbd>Y</kbd>
    </button>
  );
  const type = canFix && (
    <button
      key="type"
      type="button"
      className={isTyping ? undefined : "plain"}
      aria-keyshortcuts="E"
      disabled={busy}
      onClick={begin}
    >
      {wording?.no ?? "Change it"} <kbd>E</kbd>
    </button>
  );
  const one = looked && (
    <button
      key="one"
      type="button"
      className="plain"
      aria-keyshortcuts="E"
      disabled={busy}
      onClick={() => choose(looked)}
    >
      No, not for {looked.where.toLowerCase()} <kbd>E</kbd>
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
    >
      {which && <p className="which">{which}</p>}
      <h2 id={`${id}name`}>
        {fixing ? `What is the ${thingOf(item)}?` : (wording?.question ?? item.name)}
      </h2>
      {fixing ? (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (!busy && text.trim()) fix(text);
          }}
        >
          <label htmlFor={`${id}fix`}>The right {thingOf(item)}</label>
          <input
            ref={input}
            id={`${id}fix`}
            value={text}
            autoComplete="off"
            aria-describedby={`${id}how ${problem ? `${id}problem` : ""}`}
            onChange={(event) => setText(event.target.value)}
          />
          <p id={`${id}how`} className="how">
            {HOW[field ?? ""]}
          </p>
          <div className="answers bar">
            <button type="submit" disabled={busy || !text.trim()}>
              Save <kbd>Enter</kbd>
            </button>
            {!isNothing && (
              <button type="button" className="plain" disabled={busy} onClick={() => fix(null)}>
                Nothing is printed
              </button>
            )}
            <button type="button" className="aside" onClick={stop}>
              Cancel <kbd>Esc</kbd>
            </button>
          </div>
        </form>
      ) : (
        <p id={`${id}value`} className={cn("value", value?.kind === "empty" && "quiet", isLines && "sum")}>
          {item.shown}
        </p>
      )}
      {wording && (
        <p id={`${id}look`} className="look">
          {(fixing && wording.typing) || wording.look}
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
          <Invoices items={item.together} looked={looked} look={show} />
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
        {suggestions.length > 0 && <p>An agent suggests something else. Its reason is with it</p>}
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
        <div className="answers bar">
          {item.open && (isTyping ? [type, keep] : [keep, type, one])}
          <button
            type="button"
            className={item.open ? "aside" : undefined}
            aria-keyshortcuts={item.open ? "S" : "Enter"}
            disabled={busy}
            onClick={skip}
          >
            {item.open ? "Skip for now" : "Go on"} <kbd>{item.open ? "S" : "Enter"}</kbd>
          </button>
          {!item.open && type}
          {previous && (
            <button
              type="button"
              className="aside previous"
              aria-keyshortcuts="P"
              disabled={busy}
              onClick={previous}
            >
              {isInside ? "Back to all" : "Previous"} <kbd>P</kbd>
            </button>
          )}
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

/** The invoices that the answer covers. Each is a button that shows its page, with the spot marked. */
function Invoices({
  items,
  looked,
  look,
}: {
  items: Item[];
  looked: Item | null;
  look: (item: Item) => void;
}) {
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => {
    if (list.current) bringInSight(list.current, list.current.querySelector("[aria-pressed=true]"));
  }, [looked]);
  return (
    <ul ref={list} className="covers" aria-label="Your answer covers">
      {items.map((item) => (
        <li key={item.key}>
          <button
            type="button"
            className="plain"
            aria-pressed={item.key === looked?.key}
            onClick={() => look(item)}
          >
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

/** What is in the field when somebody begins to type. */
function typed({ value }: Item): string {
  return value?.value ?? value?.printed ?? "";
}
