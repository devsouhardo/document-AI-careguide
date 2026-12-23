import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import type { PageProgress } from "@/lib/documents";

import type { Invoice, Value } from "@/lib/results";

import { Result } from "./result";

const auth = vi.hoisted(() => ({ getToken: async () => "their-token" }));
vi.mock("@clerk/react", () => ({ useAuth: () => auth }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const printed = (value: string): Value => ({ kind: "printed", value, printed: value, status: "needs_review" });
const empty = (reason: Value["reason"], text: string | null = null): Value => {
  return { kind: "empty", reason, printed: text, status: "needs_review" };
};
const invoice: Invoice = {
  id: "i",
  revision: 1,
  invoice_number: printed("NW-1"),
  invoice_date: empty("unclear", "03/04/2026"),
  supplier: printed("Northwind"),
  customer: empty("not_printed"),
  currency: printed("USD"),
  subtotal: { ...empty("not_printed"), checks: [{ result: "fail", detail: "The AI gave 9.00" }] },
  tax: empty("not_printed"),
  total: printed("10.50"),
  line_items: [
    { description: printed("Paper"), quantity: printed("2"), unit_price: printed("5.25"), amount: printed("10.50") },
  ],
  pages: [1],
  checks: [],
};

function answer(status: number, body: unknown, pages: PageProgress[] = []) {
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify(body), { status }));
  const reading = (body as { complete?: boolean }).complete === false;
  render(<Result documentId="a" pages={pages} version="1" reading={reading} />);
}
const field = (name: string) => screen.getByText(name, { selector: "dt" }).nextElementSibling?.textContent;

test("shows values, and says why one is empty instead of showing a zero", async () => {
  answer(200, { complete: true, invoices: [invoice], next: null });

  await screen.findByRole("region", { name: "Invoice 1" });
  expect(field("Total")).toBe("10.50");
  expect(field("Tax")).toBe("Not printed");
  expect(field("Date")).toBe("Unclear: 03/04/2026");
  expect(field("Subtotal")).toBe("Not printedThe AI gave 9.00");
  const cells = within(screen.getByRole("table")).getAllByRole("cell");
  expect(cells.map((cell) => cell.textContent)).toEqual(["Paper", "2", "5.25", "10.50"]);
});

test("shows every invoice, also one without lines", async () => {
  answer(200, { complete: true, invoices: [invoice, { ...invoice, line_items: empty("not_printed") }], next: null });

  await screen.findByRole("heading", { name: "Invoice 2" });
  expect(screen.getAllByRole("table")).toHaveLength(1);
  expect(screen.getByText("No lines: Not printed")).toBeDefined();
});

test("says so when there is nothing to show", async () => {
  answer(200, { complete: true, invoices: [], next: null });
  expect(await screen.findByText("No invoices found in this file.")).toBeDefined();
  cleanup();
  answer(409, { detail: "This file hasn't been read" });
  expect((await screen.findByRole("alert")).textContent).toBe("This file hasn't been read");
});

test("names every page that is in no invoice", async () => {
  answer(200, { complete: true, invoices: [invoice], next: null }, [
    { page: 1, state: "done", outcome: "used", detail: null, attempts: 0 },
    { page: 2, state: "done", outcome: "irrelevant", detail: "This page has no invoice", attempts: 0 },
    { page: 3, state: "done", outcome: "flagged", detail: "Nothing was found on it", attempts: 0 },
    { page: 4, state: "failed", outcome: "failed", detail: "The AI didn't answer", attempts: 1 },
  ]);

  const list = await screen.findByRole("list", { name: "Pages without an invoice" });
  const items = within(list).getAllByRole("listitem");
  expect(items.map((item) => item.textContent)).toEqual([
    "Page 2: This page has no invoice",
    "Page 3: Nothing was found on it",
  ]);
});

test("lets a person split pages, and shows the file put together again", async () => {
  const sent: [string, unknown][] = [];
  let split = false;
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    if (init?.method === "PUT") {
      sent.push([url, JSON.parse(String(init.body))]);
      split = true;
      return Response.json({ id: "a", status: "done" });
    }
    const whole = { ...invoice, pages: [1, 2], checks: [{ result: "fail", detail: "Not certain" }] };
    return Response.json({ complete: true, invoices: split ? [invoice, { ...invoice, pages: [2] }] : [whole], next: null });
  });
  render(<Result documentId="a" pages={[]} version="1" reading={false} />);

  await screen.findByText("Pages 1, 2");
  expect(screen.getByText("Not certain")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Split before page 2" }));

  await screen.findByRole("button", { name: "Join with page 1" });
  expect(screen.getAllByRole("region", { name: /Invoice/ })).toHaveLength(2);
  expect(sent.map(([url, body]) => [new URL(url).pathname, body])).toEqual([
    ["/documents/a/pages/2/start", { choice: "split" }],
  ]);
});

test("fetches more than one hundred invoices in parts", async () => {
  vi.stubGlobal("fetch", async (url: string) => {
    const more = url.endsWith("?skip=100");
    return Response.json({ complete: true, invoices: [invoice], next: more ? null : 100 });
  });
  render(<Result documentId="a" pages={[]} version="1" reading={false} />);
  expect(await screen.findByRole("heading", { name: "Invoice 2" })).toBeDefined();
});

test("shows finished pages before the rest, without offering to join them yet", async () => {
  answer(200, { complete: false, invoices: [invoice, { ...invoice, pages: [2] }], next: null });
  expect(await screen.findByText(/still being read/)).toBeDefined();
  expect(screen.queryByText("No invoices found in this file.")).toBeNull();
  const join = screen.getByRole<HTMLButtonElement>("button", { name: "Join with page 1" });
  expect(join.disabled).toBe(true);
});
