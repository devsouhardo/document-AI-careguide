"use client";

import { ArrowLeft, Search, SlidersHorizontal, X } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";

import { Button, buttonVariants } from "@/components/ui/button";
import { addressFor, PARTS, queryOf } from "@/lib/search";

import { Hits } from "./hits";

const STATUSES: Record<string, string> = {
  needs_review: "Something to check",
  confirmed: "Everything confirmed",
};

/** What each filter is called once it is set. The words have their own place. */
const FILTERS: [part: string, name: string][] = [
  ["supplier", "Supplier"],
  ["date_from", "From"],
  ["date_to", "To"],
  ["amount_min", "Total from"],
  ["amount_max", "Total to"],
  ["currency", "Currency"],
  ["status", "Status"],
];

const FIELD =
  "mt-1 block h-10 w-full rounded-lg border border-[var(--edge)] bg-card px-2.5 font-sans text-base text-foreground pointer-coarse:h-11";

/**
 * Finds invoices among the files. What is searched for is in the address, so it can be reloaded and
 * kept. The results take the place of the children, which stay as they are, with their uploads.
 */
export function SearchView({ isShown, children }: { isShown: boolean; children?: ReactNode }) {
  const router = useRouter();
  const params = useSearchParams();
  const query = queryOf((part) => params.get(part));
  const form = useRef<HTMLFormElement>(null);
  const [again, setAgain] = useState(0);
  const [isOpen, setIsOpen] = useState(false);

  // The address decides, also after going back. The fields themselves stay, and so does the focus.
  useEffect(() => {
    const asked = new URLSearchParams(query);
    for (const part of PARTS) {
      const field = form.current?.elements.namedItem(part);
      if (field instanceof HTMLInputElement || field instanceof HTMLSelectElement) {
        field.value = asked.get(part) ?? "";
      }
    }
  }, [query, isShown]);

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const given = new FormData(event.currentTarget);
    const next = queryOf((part) => String(given.get(part) ?? ""));
    setIsOpen(false);
    // The address wouldn't change, so nothing would happen. But the last try may have failed.
    if (next === query) setAgain((times) => times + 1);
    else router.push(addressFor(next));
  };
  const set = FILTERS.filter(([part]) => params.get(part)?.trim());
  const without = (gone: string) => queryOf((part) => (part === gone ? null : params.get(part)));

  return (
    <>
      {(isShown || query) && (
        <form
          ref={form}
          role="search"
          onSubmit={submit}
          // The browser can't point at a wrong value in a filter that is out of sight.
          onInvalidCapture={() => setIsOpen(true)}
          className="grid grid-cols-1 gap-3"
        >
          <div className="flex gap-2">
            <div className="relative min-w-0 flex-1">
              <label className="sr-only" htmlFor="words">
                Words, or what the invoice is about
              </label>
              <Search
                aria-hidden="true"
                className="pointer-events-none absolute top-1/2 left-3.5 size-4.5 -translate-y-1/2 text-muted-foreground"
              />
              <input
                id="words"
                name="q"
                type="search"
                enterKeyHint="search"
                maxLength={200}
                placeholder="Find an invoice by supplier, number or what it is about"
                // Emptying it brings the files back.
                onChange={(event) => {
                  if (!event.target.value && params.get("q")) router.push(addressFor(without("q")));
                }}
                className="h-11 w-full rounded-xl border border-[var(--edge)] bg-card pr-3 pl-10 font-sans text-base text-ellipsis text-foreground placeholder:text-muted-foreground focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-ring [&::-webkit-search-cancel-button]:hidden"
              />
            </div>
            <Button type="submit" variant="outline" className="h-11 rounded-xl max-sm:sr-only">
              Search
            </Button>
            <Button
              variant="outline"
              aria-expanded={isOpen}
              aria-controls="filters"
              onClick={() => setIsOpen(!isOpen)}
              className="h-11 rounded-xl"
            >
              <SlidersHorizontal aria-hidden="true" className="size-4" />
              <span className="max-sm:sr-only">Filters</span>
            </Button>
          </div>
          <div
            id="filters"
            hidden={!isOpen}
            className="grid-cols-2 gap-x-4 gap-y-3 rounded-2xl bg-card p-4 shadow-sheet not-[[hidden]]:grid sm:grid-cols-4 sm:p-5"
          >
            <Field label="Supplier" className="col-span-2">
              <input name="supplier" maxLength={200} className={FIELD} />
            </Field>
            <Field label="Status" className="col-span-2">
              <select name="status" className={FIELD}>
                <option value="">Any</option>
                {Object.entries(STATUSES).map(([value, name]) => (
                  <option key={value} value={value}>
                    {name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="From date" className="max-sm:col-span-2">
              <input name="date_from" type="date" className={FIELD} />
            </Field>
            <Field label="To date" className="max-sm:col-span-2">
              <input name="date_to" type="date" className={FIELD} />
            </Field>
            <Amount name="amount_min" label="Total from" />
            <Amount name="amount_max" label="Total to" />
            <Field label="Currency">
              <input
                name="currency"
                className={`${FIELD} uppercase`}
                maxLength={3}
                pattern="[A-Za-z]{3}"
                title="Three letters, such as USD"
              />
            </Field>
            <div className="col-span-full">
              <Button type="submit" variant="outline">
                Apply filters
              </Button>
            </div>
          </div>
          {query && (
            <div className="flex flex-wrap items-center gap-2 text-[0.8125rem]">
              <Link
                href="/"
                className={buttonVariants({ variant: "outline", size: "sm", className: "rounded-full" })}
              >
                <ArrowLeft aria-hidden="true" className="size-3.5" />
                All files
              </Link>
          {set.map(([part, name]) => (
            <Link
              key={part}
              href={addressFor(without(part))}
              className={buttonVariants({ variant: "outline", size: "sm", className: "max-w-full rounded-full bg-muted" })}
            >
              <span className="sr-only">Remove the filter </span>
              <span className="truncate">
                {name}: {STATUSES[params.get(part) ?? ""] ?? params.get(part)}
              </span>
              <X aria-hidden="true" className="size-3.5" />
            </Link>
          ))}
            </div>
          )}
        </form>
      )}
      {query && <Hits key={`${again} ${query}`} query={query} />}
      <div hidden={Boolean(query)} className="grid-cols-1 gap-6 not-[[hidden]]:grid">
        {children}
      </div>
    </>
  );
}

function Field({
  label,
  className,
  children,
}: {
  label: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <label className={`min-w-0 text-[0.8125rem] text-muted-foreground ${className ?? ""}`}>
      {label}
      {children}
    </label>
  );
}

/** Text and not a number field, because that would turn the amount into a float. */
function Amount({ name, label }: { name: string; label: string }) {
  return (
    <Field label={label}>
      <input
        name={name}
        inputMode="decimal"
        maxLength={40}
        pattern="-?[0-9]+(\.[0-9]+)?"
        title="Digits, with a point for the decimals, such as 1250.00"
        className={FIELD}
      />
    </Field>
  );
}
