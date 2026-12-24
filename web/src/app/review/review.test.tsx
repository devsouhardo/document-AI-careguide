import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import type { Invoice, Line, LostCorrection, Results, Value } from "@/lib/results";

import { itemsOf } from "./questions";
import { ReviewView } from "./review-view";

const auth = vi.hoisted(() => ({ getToken: async () => "their-token" }));
vi.mock("@clerk/react", () => ({ useAuth: () => auth }));
const address = vi.hoisted(() => ({ query: "id=a" }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(address.query) }));

const box = { left: 0.1, top: 0.2, right: 0.3, bottom: 0.4 };
const good = (value: string): Value => ({
  kind: "printed",
  value,
  printed: value,
  place: { kind: "page", page: 1, box },
  status: "confirmed",
  checks: [],
});
const doubtful = (value: string, ...why: string[]): Value => ({
  ...good(value),
  status: "needs_review",
  checks: why.map((detail) => ({ result: "fail", detail })),
});
const missing: Value = { kind: "empty", reason: "not_read", place: null, status: "needs_review" };
const invoice: Invoice = {
  id: "i",
  revision: 4,
  invoice_number: good("NW-1"),
  invoice_date: good("2026-03-14"),
  supplier: good("Northwind"),
  customer: good("Clinic"),
  currency: good("USD"),
  subtotal: good("940.00"),
  tax: doubtful("9.00"),
  total: doubtful("950.00", "The lines add up to 940.00, not 950.00"),
  line_items: [
    {
      description: good("Paper"),
      quantity: good("1"),
      unit_price: good("940.00"),
      amount: good("940.00"),
    },
  ],
  pages: [1, 2],
  checks: [],
};

let found: Partial<Results>;
let reply: (body: Record<string, unknown>) => Response;
const sent: [method: string, path: string, body: unknown][] = [];

beforeEach(() => {
  address.query = "id=a";
  sent.length = 0;
  found = { invoices: [invoice] };
  // Accepts, as the API does: the value is confirmed and the revision goes up.
  reply = (body) => {
    const field = body.field as "tax" | "total";
    const value = { ...invoice[field], status: "confirmed", decision: { id: "d" } };
    const now = { ...found.invoices?.[0], [field]: value, revision: 5 } as Invoice;
    found = { ...found, invoices: [now] };
    return Response.json(now);
  };
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const { pathname } = new URL(url);
    if (init?.method) {
      const body = init.body ? JSON.parse(String(init.body)) : null;
      sent.push([init.method, pathname, body]);
      return body ? reply(body) : new Response(null, { status: 204 });
    }
    if (pathname.endsWith("/status")) {
      return Response.json({ id: "a", filename: "a.pdf", status: "done", pages: [], to_review: 2 });
    }
    if (pathname.endsWith("/image")) {
      return Response.json({ url: "https://storage/1", width: 612, height: 792 });
    }
    return Response.json({ complete: true, next: null, lost_corrections: [], ...found });
  });
  Element.prototype.scrollTo = () => {};
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const group = () => document.querySelector("[role=group]") as HTMLElement;
const press = (key: string, more = {}) => act(async () => void fireEvent.keyDown(group(), { key, ...more }));

test("asks one question at a time, with the reason and the spot, and goes on by itself", async () => {
  render(<ReviewView />);
  await screen.findByRole("heading", { name: "Tax" });
  await waitFor(() => expect(document.activeElement).toBe(group()));
  expect(screen.getByText("Nothing else in the file confirms this")).toBeDefined();
  expect((await screen.findByTestId("mark")).style.top).toBe("20%");

  await press("a");
  expect(screen.getByRole("heading", { name: "Total" })).toBeDefined();
  expect(document.activeElement).toBe(group());
  expect(screen.getByText("The lines add up to 940.00, not 950.00")).toBeDefined();
  expect(screen.getByRole("status").textContent).toBe("1 question left");
  expect(sent).toEqual([
    ["PATCH", "/invoices/i", { revision: 4, field: "tax", line: null, action: "accept" }],
  ]);

  await press("a");
  expect(document.activeElement).toBe(
    screen.getByRole("heading", { name: "Everything is checked" }),
  );
});

test("a key that is held down, or used with Ctrl, answers nothing", async () => {
  render(<ReviewView />);
  await screen.findByRole("heading", { name: "Tax" });
  await press("a", { repeat: true });
  await press("a", { ctrlKey: true });
  expect(sent).toEqual([]);
});

test("fixes a value, and says why one can't be understood", async () => {
  reply = () =>
    Response.json({ detail: "Write the amount with a point for the cents" }, { status: 422 });
  render(<ReviewView />);
  await screen.findByRole("heading", { name: "Tax" });
  await press("f");
  const input = screen.getByLabelText<HTMLInputElement>("The right value");
  expect(input.value).toBe("9.00");
  expect(document.activeElement).toBe(input);
  // The letters of the value itself aren't shortcuts.
  await act(async () => void fireEvent.keyDown(input, { key: "a" }));
  fireEvent.change(input, { target: { value: "nine" } });
  await act(async () => void fireEvent.submit(input));
  expect(screen.getByRole("alert").textContent).toBe("Write the amount with a point for the cents");
  expect(screen.getByLabelText<HTMLInputElement>("The right value").value).toBe("nine");

  await act(async () => screen.getByRole("button", { name: "Nothing is printed" }).click());
  expect(sent.map(([, , body]) => body)).toEqual([
    { revision: 4, field: "tax", line: null, action: "change", value: "nine" },
    { revision: 4, field: "tax", line: null, action: "change", value: null },
  ]);
});

test("shows the invoice as it is now when someone else changed it", async () => {
  reply = () => {
    found = { invoices: [{ ...invoice, revision: 9, tax: doubtful("8.00") }] };
    return Response.json({ detail: "changed" }, { status: 409 });
  };
  render(<ReviewView />);
  await screen.findByRole("heading", { name: "Tax" });
  await press("a");
  expect((await screen.findByRole("alert")).textContent).toMatch(/changed in the meantime/);
  expect(await screen.findByText("8.00", { selector: ".value" })).toBeDefined();
});

test("a correction that no longer fits is explained and can be removed", async () => {
  const lost: LostCorrection = {
    id: "c",
    field: "total",
    before: "950.00",
    value: "940.00",
    page: 2,
    sheet: null,
    cell: null,
  };
  found = { invoices: [], lost_corrections: [lost] };
  render(<ReviewView />);
  await screen.findByRole("heading", { name: "Your correction of “Total”" });
  expect(screen.getByText(/You changed 950.00 to 940.00/)).toBeDefined();
  expect(screen.queryByRole("button", { name: /Fix/ })).toBeNull();
  found = { invoices: [], lost_corrections: [] };
  await press("a");
  expect(sent).toEqual([["DELETE", "/corrections/c", null]]);
  expect(await screen.findByRole("heading", { name: "Everything is checked" })).toBeDefined();
});

test("a value that wasn't found shows the whole page, and the other pages of the invoice", async () => {
  found = { invoices: [{ ...invoice, tax: missing }] };
  render(<ReviewView />);
  expect(await screen.findByText(/There is no exact spot for this/)).toBeDefined();
  expect(screen.queryByTestId("mark")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Show page 2" }));
  expect(await screen.findByRole("img", { name: "Page 2 of the file" })).toBeDefined();
});

test("asks what the API counts as open", () => {
  const joined = { name: "pages_joined", result: "fail" as const, detail: "Not certain" };
  const same = { name: "duplicate", result: "fail" as const, detail: "Maybe a duplicate" };
  const open = (complete: boolean, more: Partial<Invoice>) =>
    itemsOf({
      complete,
      next: null,
      lost_corrections: [],
      invoices: [{ ...invoice, tax: missing, ...more }],
    })
      .filter((item) => item.open)
      .map((item) => item.name);

  expect(open(true, { checks: [joined, same] })).toEqual(["The whole invoice", "Tax", "Total"]);
  expect(open(true, { checks: [joined], decision: { id: "d" } })).toEqual(["Tax", "Total"]);
  expect(open(true, { checks: [same] })).toEqual(["Tax", "Total"]);
  // Something that is missing may still be on a page that is being read.
  expect(open(false, { checks: [joined] })).toEqual(["Total"]);
  expect(open(true, { line_items: missing })).toEqual(["Tax", "Total", "Lines"]);
});

const unheaded = (value: Value): Value => ({
  ...value,
  status: "needs_review",
  checks: [{ name: "layout", result: "not_checked", detail: "Nothing says so" }],
});
const nothing: Value = { kind: "empty", reason: "not_printed", place: null, status: "needs_review" };
const till: Invoice = {
  ...invoice,
  tax: good("9.00"),
  total: good("950.00"),
  line_items: [
    {
      description: unheaded(good("Paper")),
      quantity: unheaded(good("7")),
      unit_price: unheaded(nothing),
      amount: good("940.00"),
    },
  ],
};

const inLines = () => within(screen.getByRole("region", { name: "The lines" }));

test("asks once about lines without headings, and shows every value it covers", async () => {
  found = { invoices: [till] };
  reply = () => {
    found = { invoices: [{ ...invoice, tax: good("9.00"), total: good("950.00") }] };
    return Response.json(found.invoices?.[0]);
  };
  render(<ReviewView />);
  await screen.findByRole("heading", { name: "A line without column headings" });
  expect(screen.getByRole("status").textContent).toBe("1 question left");
  const covered = inLines().getAllByRole("button");
  expect(covered.map((one) => one.getAttribute("aria-label"))).toEqual([
    "Line 1, Description: Paper",
    "Line 1, Quantity: 7",
    "Line 1, Unit price: Not printed",
  ]);

  await press("a");
  const values = ["description", "quantity", "unit_price"].map((field) => ({ line: 1, field }));
  expect(sent).toEqual([["POST", "/invoices/i/accept", { revision: 4, values }]]);
  expect(screen.getByRole("heading", { name: "Everything is checked" })).toBeDefined();
});

test("one value of a joint question can be fixed alone, and the rest is asked again", async () => {
  found = { invoices: [till] };
  reply = () => {
    const [line] = till.line_items as Line[];
    const lines = [{ ...line, quantity: good("1") }] as Line[];
    found = { invoices: [{ ...till, revision: 5, line_items: lines }] };
    return Response.json(found.invoices?.[0]);
  };
  render(<ReviewView />);
  const wrong = await screen.findByRole("button", { name: "Line 1, Quantity: 7" });
  await act(async () => wrong.click());
  expect(screen.getByRole("heading", { name: "Quantity" })).toBeDefined();
  expect(document.activeElement).toBe(group());

  await press("f");
  const input = screen.getByLabelText("The right value");
  fireEvent.change(input, { target: { value: "1" } });
  await act(async () => void fireEvent.submit(input));
  expect(sent).toEqual([
    ["PATCH", "/invoices/i", { revision: 4, field: "quantity", line: 1, action: "change", value: "1" }],
  ]);
  expect(screen.getByRole("heading", { name: "A line without column headings" })).toBeDefined();
  expect(inLines().getAllByRole("button")).toHaveLength(2);
});

test("a line value with a fault is asked about alone", () => {
  const [line] = till.line_items as Line[];
  const faulty = doubtful("7", "The AI read 7, but OCR read 1");
  faulty.checks?.push({ name: "layout", result: "not_checked", detail: "Nothing says so" });
  const items = itemsOf({
    complete: true,
    next: null,
    lost_corrections: [],
    invoices: [{ ...till, line_items: [{ ...line, quantity: faulty } as Line] }],
  });
  expect(items.filter((one) => one.open && !one.askedIn).map((one) => one.name)).toEqual([
    "A line without column headings",
    "Quantity",
  ]);
});

test("opens at the value that the address names, also a confirmed one, then goes on as usual", async () => {
  address.query = "id=a&invoice=i&field=description&line=1";
  render(<ReviewView />);
  expect(await screen.findByRole("heading", { name: "Description" })).toBeDefined();
  await press("s");
  expect(screen.getByRole("heading", { name: "Tax" })).toBeDefined();
});

test("a value that is gone from the file leads to the first open one", async () => {
  address.query = "id=a&invoice=old&field=supplier";
  render(<ReviewView />);
  expect(await screen.findByRole("heading", { name: "Tax" })).toBeDefined();
});
