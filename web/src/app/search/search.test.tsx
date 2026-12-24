import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { amountOf, type Found, type Hit } from "@/lib/search";

import { SearchView } from "./search-view";

const auth = vi.hoisted(() => ({ getToken: async () => "their-token" }));
const address = vi.hoisted(() => ({ query: "", push: vi.fn() }));
vi.mock("@clerk/react", () => ({ useAuth: () => auth }));
vi.mock("next/navigation", () => ({
  useRouter: () => address,
  useSearchParams: () => new URLSearchParams(address.query),
}));

const good = (value: string) => ({ value, printed: value, status: "confirmed", reason: null }) as const;
const hit: Hit = {
  invoice_id: "i",
  document_id: "d",
  filename: "sample.pdf",
  complete: true,
  status: "needs_review",
  invoice_number: good("CR-0077"),
  invoice_date: good("2026-02-27"),
  supplier: good("Cedar Ridge Plumbing"),
  customer: { value: null, printed: null, status: "confirmed", reason: "not_printed" },
  currency: good("USD"),
  total: { value: "327.6", printed: "327.60", status: "needs_review", reason: null },
  matches: [{ by: "words", field: "description", line: 2, text: "Labour", status: "needs_review" }],
  words_missing: [],
  spot: { field: "description", line: 2, page: 4, sheet: null, cell: null },
};
const used: Found["meaning"] = { state: "used", why: null, not_ready: 0 };

let reply: (query: URLSearchParams) => Response;
const asked: string[] = [];

beforeEach(() => {
  asked.length = 0;
  address.push.mockClear();
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    // The words are sent, and never in the address.
    expect([new URL(url).pathname, new URL(url).search, init.method]).toEqual(["/search", "", "POST"]);
    const body = JSON.parse(String(init.body)) as Record<string, string>;
    asked.push(String(new URLSearchParams(body)));
    return reply(new URLSearchParams(body));
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const finds = (results: Partial<Hit>[], more: Partial<Found> = {}) => {
  reply = () =>
    Response.json({ results: results.map((one) => ({ ...hit, ...one })), next: null, words_skipped: [], meaning: used, ...more });
};
const look = async (query: string) => {
  address.query = query;
  render(<SearchView title="Files" isShown />);
  await screen.findByText(/invoices?$/);
};
const rows = () => within(screen.getByRole("region", { name: "Results" })).getAllByRole("link");

test("shows why it was found, what isn't confirmed, and opens the right value", async () => {
  finds([{}]);
  await look("q=labour");

  const [link] = rows();
  expect(link?.textContent).toBe("Cedar Ridge Plumbing");
  expect(link?.getAttribute("href")).toBe("/documents?id=d&invoice=i&field=description&line=2&from=q%3Dlabour");
  expect(screen.getByText("sample.pdf, page 4")).toBeDefined();
  expect(screen.getByText("Total").nextSibling?.textContent).toBe("327.60 USD To check");
  // An empty value says why, and never looks like a zero.
  expect(screen.getByText("Customer").nextSibling?.textContent).toBe("not printed");
  expect(screen.getByRole("list", { name: "Why it was found" }).textContent).toBe(
    "Description: Labour To check",
  );
});

test("says that something is left to check, also when it is only a line", async () => {
  const sure = { value: "x", printed: "x", status: "confirmed" as const, reason: null };
  const fields = { invoice_number: sure, invoice_date: sure, supplier: sure, customer: sure, currency: sure, total: sure };
  finds([{ ...fields, status: "needs_review", matches: [] }, { ...fields, invoice_id: "j", status: "confirmed", matches: [] }]);
  await look("q=x");
  expect(screen.getAllByText("To check")).toHaveLength(1);
});

test("an amount has the zeros that are printed, and never other digits", () => {
  const shown = (value: string, printed: string | null) => amountOf({ value, printed });
  expect(shown("327.6", "327.60")).toBe("327.60");
  expect(shown("1250", "$1,250.00")).toBe("1250.00");
  expect(shown("-1250.5", "(1.250,50 €)")).toBe("-1250.50");
  expect(shown("1250", "1,250")).toBe("1250");
  expect(shown("50", "0050")).toBe("50");
  expect(shown("24.00", null)).toBe("24.00");
});

test("says so when the meaning couldn't be searched", async () => {
  const why = "today's free AI requests are used up";
  finds([{}], { meaning: { state: "unavailable", why, not_ready: 0 } });
  await look("q=plumber");
  expect(
    screen.getByText(/match the words only.*because today's free AI requests are used up\./),
  ).toBeDefined();
  expect(rows()).toHaveLength(1);
});

test("says which part is not ready, and names words that are missing", async () => {
  finds(
    [
      { words_missing: ["submarine"] },
      { invoice_id: "j", matches: [{ by: "meaning", field: null, line: null, text: null, status: null }] },
    ],
    { meaning: { ...used, not_ready: 2 } },
  );
  await look("q=labour+submarine");
  expect(screen.getByText(/2 new or changed invoices can only be found by their words/)).toBeDefined();
  expect(screen.getByText("Without: submarine")).toBeDefined();
  expect(screen.getByText("Similar meaning")).toBeDefined();
});

test("filters go into the address as they were typed, and nothing is searched before", async () => {
  address.query = "";
  render(<SearchView title="Files" isShown />);
  fireEvent.change(screen.getByLabelText("Total from"), { target: { value: " 0.10 " } });
  fireEvent.change(screen.getByLabelText("Status"), { target: { value: "confirmed" } });
  await act(async () => void fireEvent.submit(screen.getByRole("search")));
  expect(address.push).toHaveBeenCalledWith("/?amount_min=0.10&status=confirmed");
  expect(asked).toEqual([]);
});

test("the results take the place of the files, and emptying the words brings them back", async () => {
  finds([{}]);
  address.query = "q=cedar&currency=USD";
  render(<SearchView title="Files" isShown>The files</SearchView>);
  await screen.findByText("1 invoice");
  // They are still there, because an upload may be going on among them.
  expect(screen.getByText("The files").hidden).toBe(true);
  fireEvent.change(screen.getByLabelText(/^Words/), { target: { value: "" } });
  expect(address.push).toHaveBeenCalledWith("/?currency=USD");

  cleanup();
  address.query = "";
  render(<SearchView title="Files" isShown>The files</SearchView>);
  expect(screen.getByText("The files").hidden).toBe(false);
});

test("the fields show what the address says", async () => {
  finds([]);
  await look("supplier=cedar&currency=USD");
  expect((screen.getByLabelText("Supplier") as HTMLInputElement).value).toBe("cedar");
  expect((screen.getByLabelText("Currency") as HTMLInputElement).value).toBe("USD");
  expect(asked).toEqual(["supplier=cedar&currency=USD&skip=0"]);
  expect(screen.getByRole("status").textContent).toBe("0 invoices");
  expect(screen.getByRole("link", { name: "Start over" }).getAttribute("href")).toBe("/");
  // Each one can be taken away by itself.
  const chip = screen.getByRole("link", { name: /^Remove the filter\s*Supplier: cedar$/ });
  expect(chip.getAttribute("href")).toBe("/?currency=USD");
});

test("shows more when asked, and nothing twice", async () => {
  reply = (query) =>
    Response.json(
      query.get("skip") === "2"
        ? { results: [{ ...hit, invoice_id: "b" }, { ...hit, invoice_id: "c" }], next: null, words_skipped: [], meaning: used }
        : { results: [{ ...hit, invoice_id: "a" }, { ...hit, invoice_id: "b" }], next: 2, words_skipped: [], meaning: used },
    );
  await look("currency=USD");
  expect(rows()).toHaveLength(2);
  await act(async () => screen.getByRole("button", { name: "Show more" }).click());
  expect(rows()).toHaveLength(3);
  expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
});

test("a cell stands for the page in a spreadsheet", async () => {
  finds([{ spot: { field: "total", line: null, page: null, sheet: "Invoices", cell: "H4" } }]);
  await look("q=cedar");
  expect(screen.getByText("sample.pdf, sheet “Invoices”, cell H4")).toBeDefined();
});

test("a search that is refused says why", async () => {
  reply = () => Response.json({ detail: "Not now" }, { status: 503 });
  address.query = "q=x";
  render(<SearchView title="Files" isShown />);
  expect((await screen.findByRole("alert")).textContent).toBe("Not now");
});

test("the same search can be tried again after an error or without the meaning", async () => {
  reply = () => Response.json({ detail: "Not now" }, { status: 503 });
  address.query = "q=tap";
  render(<SearchView title="Files" isShown />);
  await screen.findByRole("alert");
  const again = () => act(async () => void fireEvent.submit(screen.getByRole("search")));

  finds([{}], { meaning: { state: "unavailable", why: "the AI didn't answer", not_ready: 0 } });
  await again();
  expect(await screen.findByText(/match the words only/)).toBeDefined();
  expect(screen.queryByRole("alert")).toBeNull();

  finds([{}]);
  await again();
  await screen.findByText("1 invoice");
  expect(screen.queryByText(/match the words only/)).toBeNull();
  expect(asked).toEqual(["q=tap&skip=0", "q=tap&skip=0", "q=tap&skip=0"]);
  expect(address.push).not.toHaveBeenCalled();
});

test("names the words that were too many", async () => {
  finds([{}], { words_skipped: ["gloves", "tap"] });
  await look("q=many");
  expect(screen.getByText(/weren’t looked for: gloves, tap\./)).toBeDefined();
});
