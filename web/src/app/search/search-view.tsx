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

const FORM = "search";

/**
 * The head of the files, with a search among their invoices. What is searched for is in the
 * address, so it can be reloaded and kept. The results take the place of the children, which stay
 * as they are, with their uploads.
 */
export function SearchView({
  title,
  isShown,
  action,
  children,
}: {
  title: string;
  /** Whether there is anything to search. */
  isShown: boolean;
  /** The main thing to do here, beside the search. */
  action?: ReactNode;
  children?: ReactNode;
}) {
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

  const isActive = isShown || query !== "";
  return (
    <div className="grid grid-cols-1 gap-5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-4">
        <h1 className="m-0 flex-1 text-3xl tracking-tighter">{title}</h1>
        {isActive && (
          <form
            id={FORM}
            ref={form}
            role="search"
            onSubmit={submit}
            className="relative max-sm:order-1 max-sm:basis-full sm:w-80 lg:w-96"
          >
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
              placeholder="Find an invoice"
              // Emptying it brings the files back.
              onChange={(event) => {
                if (!event.target.value && params.get("q")) router.push(addressFor(without("q")));
              }}
              className="peer h-11 w-full rounded-xl border border-[var(--edge)] bg-card pr-21 pl-10 pointer-coarse:pr-23 font-sans text-base text-ellipsis text-foreground placeholder:text-muted-foreground focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-ring [&::-webkit-search-cancel-button]:hidden"
            />
            <Button
              variant="ghost"
              aria-label="Clear the search"
              title="Clear the search"
              onClick={() => {
                const words = form.current?.elements.namedItem("q");
                if (!(words instanceof HTMLInputElement)) return;
                words.value = "";
                words.focus();
                if (params.get("q")) router.push(addressFor(without("q")));
              }}
              className="absolute top-1 right-11 size-9 px-0 peer-placeholder-shown:hidden pointer-coarse:top-0 pointer-coarse:size-11"
            >
              <X aria-hidden="true" className="size-4" />
            </Button>
            <Button
              variant="ghost"
              aria-label="Filters"
              title="Filters"
              aria-expanded={isOpen}
              aria-controls="filters"
              onClick={() => setIsOpen(!isOpen)}
              className="absolute top-1 right-1 size-9 px-0 pointer-coarse:top-0 pointer-coarse:right-0 pointer-coarse:size-11"
            >
              <SlidersHorizontal aria-hidden="true" className="size-4" />
            </Button>
          </form>
        )}
        {action}
      </div>
      {isActive && (
        <div
          id="filters"
          hidden={!isOpen}
          // The browser can't point at a wrong value in a filter that is out of sight.
          onInvalidCapture={() => setIsOpen(true)}
          className="grid-cols-2 gap-x-4 gap-y-3 rounded-2xl bg-card p-4 shadow-sheet not-[[hidden]]:grid sm:grid-cols-4 sm:p-5"
        >
            <Field label="Supplier" className="col-span-2">
              <input form={FORM} name="supplier" maxLength={200} className={FIELD} />
            </Field>
            <Field label="Status" className="col-span-2">
              <select form={FORM} name="status" className={FIELD}>
                <option value="">Any</option>
                {Object.entries(STATUSES).map(([value, name]) => (
                  <option key={value} value={value}>
                    {name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="From date" className="max-sm:col-span-2">
              <input form={FORM} name="date_from" type="date" className={FIELD} />
            </Field>
            <Field label="To date" className="max-sm:col-span-2">
              <input form={FORM} name="date_to" type="date" className={FIELD} />
            </Field>
            <Amount name="amount_min" label="Total from" />
            <Amount name="amount_max" label="Total to" />
            <Field label="Currency">
              <input
                form={FORM}
                name="currency"
                className={`${FIELD} uppercase`}
                maxLength={3}
                pattern="[A-Za-z]{3}"
                title="Three letters, such as USD"
              />
            </Field>
            <div className="col-span-full">
              <Button form={FORM} type="submit" variant="outline">
                Apply filters
              </Button>
            </div>
        </div>
      )}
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
      {query && <Hits key={`${again} ${query}`} query={query} />}
      <div hidden={query !== ""}>{children}</div>
    </div>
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
        form={FORM}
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
