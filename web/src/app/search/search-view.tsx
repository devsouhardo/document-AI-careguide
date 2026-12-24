"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, useEffect, useRef, useState } from "react";

import { PARTS, queryOf } from "@/lib/search";

import { Hits } from "./hits";

export function SearchView() {
  const router = useRouter();
  const params = useSearchParams();
  const query = queryOf((part) => params.get(part));
  const form = useRef<HTMLFormElement>(null);
  const [again, setAgain] = useState(0);

  // The address decides, also after going back. The fields themselves stay, and so does the focus.
  useEffect(() => {
    const asked = new URLSearchParams(query);
    for (const part of PARTS) {
      const field = form.current?.elements.namedItem(part);
      if (field instanceof HTMLInputElement || field instanceof HTMLSelectElement) {
        field.value = asked.get(part) ?? "";
      }
    }
  }, [query]);

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const given = new FormData(event.currentTarget);
    const next = queryOf((part) => String(given.get(part) ?? ""));
    // The address wouldn't change, so nothing would happen. But the last try may have failed.
    if (next === query) setAgain((times) => times + 1);
    else router.push(next ? `/search?${next}` : "/search");
  };
  const hasFilters = PARTS.some((part) => part !== "q" && params.get(part));

  return (
    <>
      <form ref={form} role="search" className="search" onSubmit={submit}>
        <label className="words">
          Words, or what the invoice is about
          <input name="q" type="search" maxLength={200} placeholder="Such as: repairs to a tap" />
        </label>
        <details open={hasFilters}>
          <summary>Filters</summary>
          <div className="filters">
            <label>
              Supplier
              <input name="supplier" maxLength={200} />
            </label>
            <label>
              From date
              <input name="date_from" type="date" />
            </label>
            <label>
              To date
              <input name="date_to" type="date" />
            </label>
            <Amount name="amount_min" label="Total from" />
            <Amount name="amount_max" label="Total to" />
            <label>
              Currency
              <input
                name="currency"
                className="code"
                maxLength={3}
                pattern="[A-Za-z]{3}"
                title="Three letters, such as USD"
              />
            </label>
            <label>
              Status
              <select name="status">
                <option value="">Any</option>
                <option value="needs_review">Something to check</option>
                <option value="confirmed">Everything confirmed</option>
              </select>
            </label>
          </div>
        </details>
        <button type="submit">Search</button>
      </form>
      {query && <Hits key={`${again} ${query}`} query={query} />}
    </>
  );
}

/** Text and not a number field, because that would turn the amount into a float. */
function Amount({ name, label }: { name: string; label: string }) {
  return (
    <label>
      {label}
      <input
        name={name}
        inputMode="decimal"
        maxLength={40}
        pattern="-?[0-9]+(\.[0-9]+)?"
        title="Digits, with a point for the decimals, such as 1250.00"
      />
    </label>
  );
}
