import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import type { DocumentStatus } from "@/lib/documents";
import type { Invoice, Line, LostCorrection, Results, Suggestion, Value } from "@/lib/results";

import { itemsOf, sameValue } from "./questions";
import { ReviewView } from "./review-view";
import { whichOne, wordingOf } from "./wording";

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
let state: Partial<DocumentStatus>;
let lost: number;
let others: object[];
let reply: (body: Record<string, unknown>) => Response;
const sent: [method: string, path: string, body: unknown][] = [];

beforeEach(() => {
  address.query = "id=a";
  sent.length = 0;
  found = { invoices: [invoice] };
  state = {};
  lost = 0;
  others = [];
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
    if (pathname === "/documents") return Response.json({ documents: others });
    if (pathname.endsWith("/status")) {
      const file = { id: "a", filename: "a.pdf", status: "done", pages: [], to_review: 2 };
      return Response.json({ ...file, ...state });
    }
    if (pathname.endsWith("/image")) {
      return Response.json({ url: "https://storage/1", width: 612, height: 792 });
    }
    if (lost > 0) {
      lost -= 1;
      throw new TypeError("Failed to fetch");
    }
    return Response.json({ status: "done", complete: true, next: null, lost_corrections: [], ...found });
  });
  Element.prototype.scrollTo = () => {};
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const group = () => document.querySelector("[role=group]") as HTMLElement;
const press = (key: string, more = {}) => act(async () => void fireEvent.keyDown(group(), { key, ...more }));

test("asks one question at a time, with the reason and the spot, and goes on by itself", async () => {
  render(<ReviewView />);
  await screen.findByRole("heading", { name: "Is this the right tax amount?" });
  await waitFor(() => expect(document.activeElement).toBe(group()));
  expect(screen.getByText("There was nothing else in the file to check it against")).toBeDefined();
  expect((await screen.findByTestId("mark")).style.top).toBe("20%");

  await press("y");
  expect(screen.getByRole("heading", { name: "Is this the right total?" })).toBeDefined();
  expect(document.activeElement).toBe(group());
  expect(screen.getByText("The lines add up to 940.00, not 950.00")).toBeDefined();
  expect(screen.getByRole("status").textContent).toBe("1 question left");
  expect(sent).toEqual([
    ["PATCH", "/invoices/i", { revision: 4, field: "tax", line: null, action: "accept" }],
  ]);

  await press("y");
  expect(document.activeElement).toBe(
    screen.getByRole("heading", { name: "Everything is checked" }),
  );
});

test("a key works from the moment the question appears", async () => {
  const early = new MutationObserver(() => {
    if (!group()) return;
    early.disconnect();
    fireEvent.keyDown(group(), { key: "y" });
  });
  early.observe(document.body, { childList: true, subtree: true });
  render(<ReviewView />);
  expect(await screen.findByRole("heading", { name: "Is this the right total?" })).toBeDefined();
  expect(sent).toHaveLength(1);
});

test("says which question it is, and goes back to an answer to change it", async () => {
  render(<ReviewView />);
  await screen.findByText("Question 1 of 2");
  expect(screen.queryByRole("button", { name: /^Previous/ })).toBeNull();
  await press("y");
  expect(screen.getByText("Question 2 of 2")).toBeDefined();

  await press("p");
  expect(screen.getByText("Already answered")).toBeDefined();
  expect(screen.getByRole("heading", { name: "Tax" })).toBeDefined();
  expect(document.activeElement).toBe(group());
  // Going on leads to the question that was open.
  await press("Enter");
  expect(screen.getByText("Question 2 of 2")).toBeDefined();

  // Also from the end, and to one that was skipped.
  await press("s");
  expect(screen.getByRole("heading", { name: "You skipped 1 question" })).toBeDefined();
  await act(async () => screen.getByRole("button", { name: "Look at the last one again" }).click());
  expect(screen.getByRole("heading", { name: "Is this the right total?" })).toBeDefined();
  expect(screen.getByText("Question 2 of 2")).toBeDefined();
});

test("offers the next file with questions once this one has none", async () => {
  render(<ReviewView />);
  await screen.findByText("Question 1 of 2");
  await press("y");
  others = [
    { id: "a", filename: "a.pdf", to_review: 1 },
    { id: "b", filename: "b.pdf", to_review: 0 },
    { id: "c", filename: "c.pdf", to_review: 3 },
  ];
  await press("y");
  const link = await screen.findByRole("link", { name: "Go on with c.pdf" });
  expect(link.getAttribute("href")).toBe("/review?id=c");
});

test("a key that is held down, or used with Ctrl, answers nothing", async () => {
  render(<ReviewView />);
  await screen.findByRole("heading", { name: "Is this the right tax amount?" });
  await press("y", { repeat: true });
  await press("y", { ctrlKey: true });
  expect(sent).toEqual([]);
});

test("fixes a value, and says why one can't be understood", async () => {
  reply = () =>
    Response.json({ detail: "Write the amount with a point for the cents" }, { status: 422 });
  render(<ReviewView />);
  await screen.findByRole("heading", { name: "Is this the right tax amount?" });
  await press("e");
  const input = screen.getByLabelText<HTMLInputElement>(/^The right /);
  expect(input.value).toBe("9.00");
  expect(document.activeElement).toBe(input);
  // The letters of the value itself aren't shortcuts.
  await act(async () => void fireEvent.keyDown(input, { key: "a" }));
  fireEvent.change(input, { target: { value: "nine" } });
  await act(async () => void fireEvent.submit(input));
  expect(screen.getByRole("alert").textContent).toBe("Write the amount with a point for the cents");
  expect(screen.getByLabelText<HTMLInputElement>(/^The right /).value).toBe("nine");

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
  await screen.findByRole("heading", { name: "Is this the right tax amount?" });
  await press("y");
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
  await screen.findByRole("heading", { name: "Do you still need this correction?" });
  expect(screen.getByText(/You changed 950.00 to 940.00/)).toBeDefined();
  expect(screen.queryByRole("button", { name: /change it/ })).toBeNull();
  found = { invoices: [], lost_corrections: [] };
  await press("y");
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
  const open = (status: Results["status"], more: Partial<Invoice>) =>
    itemsOf({
      status,
      complete: status === "done",
      next: null,
      lost_corrections: [],
      invoices: [{ ...invoice, tax: missing, ...more }],
    })
      .filter((item) => item.open)
      .map((item) => item.name);

  expect(open("done", { checks: [joined, same] })).toEqual(["The whole invoice", "Tax", "Total"]);
  expect(open("done", { checks: [joined], decision: { id: "d" } })).toEqual(["Tax", "Total"]);
  expect(open("done", { checks: [same] })).toEqual(["Tax", "Total"]);
  // Any value can still be settled by a page that is being read.
  expect(open("processing", { checks: [joined] })).toEqual([]);
  expect(open("failed", {})).toEqual(["Tax", "Total"]);
  expect(open("done", { line_items: missing })).toEqual(["Tax", "Total", "Lines"]);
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
  await screen.findByRole("heading", { name: "Is this line right?" });
  expect(screen.getByRole("status").textContent).toBe("1 question left");
  const covered = inLines().getAllByRole("button");
  expect(covered.map((one) => one.getAttribute("aria-label"))).toEqual([
    "Line 1, Description: Paper",
    "Line 1, Quantity: 7",
    "Line 1, Unit price: Not printed",
  ]);

  await press("y");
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
  // Pressing it says that it is wrong, so only the right one is asked for.
  expect(screen.getByRole("heading", { name: "What is the quantity?" })).toBeDefined();
  const input = screen.getByLabelText("The right quantity");
  expect(document.activeElement).toBe(input);
  fireEvent.change(input, { target: { value: "1" } });
  await act(async () => void fireEvent.submit(input));
  expect(sent).toEqual([
    ["PATCH", "/invoices/i", { revision: 4, field: "quantity", line: 1, action: "change", value: "1" }],
  ]);
  expect(screen.getByRole("heading", { name: "Is this line right?" })).toBeDefined();
  expect(inLines().getAllByRole("button")).toHaveLength(2);
});

test("a line value with a fault is asked about alone", () => {
  const [line] = till.line_items as Line[];
  const faulty = doubtful("7", "The AI read 7, but OCR read 1");
  faulty.checks?.push({ name: "layout", result: "not_checked", detail: "Nothing says so" });
  const items = itemsOf({
    status: "done",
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

const lookAgain = () => act(() => vi.advanceTimersByTimeAsync(2100));

test("asks nothing while the file is being read, then begins by itself", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  found = { invoices: [invoice], status: "processing", complete: false };
  state = { status: "processing" };
  render(<ReviewView />);
  await screen.findByRole("heading", { name: "Questions come when the whole file has been read" });
  expect(screen.getByRole("status").textContent).toBe("The file is still being read");
  expect(group()).toBeNull();
  // What was read can be looked at, and doesn't pass for confirmed.
  const total = screen.getByRole("button", { name: /Total/, hidden: true });
  expect(total.textContent).toContain("Not confirmed yet");
  fireEvent.click(total);
  expect(screen.getByText(/^Not confirmed yet\. Questions come/)).toBeDefined();
  expect(screen.queryByRole("button", { name: /^Yes/ })).toBeNull();
  await press("s");
  expect(group()).toBeNull();

  found = { invoices: [invoice] };
  state = {};
  await lookAgain();
  expect(await screen.findByRole("heading", { name: "Is this the right tax amount?" })).toBeDefined();
  expect(screen.getByRole("status").textContent).toBe("2 questions left");
});

test("a paused file says when it goes on, and still asks about a lost correction", async () => {
  const lost = { id: "c", field: "total", before: "1", value: "2", page: 2, sheet: null, cell: null };
  found = { invoices: [invoice], status: "processing", complete: false, lost_corrections: [lost] };
  state = { status: "processing", paused_until: "2026-07-02T07:00:00Z", paused_why: "Used up" };
  render(<ReviewView />);
  await screen.findByRole("heading", { name: "Do you still need this correction?" });
  expect(screen.getByRole("status").textContent).toMatch(
    /^1 question left\. Paused\. Used up\. It goes on by itself after /,
  );
  await press("s");
  expect(screen.getByRole("heading", { name: "You skipped 1 question" })).toBeDefined();
  expect(screen.getByText(/^More questions come when/)).toBeDefined();
});

test("stops asking when someone reads the file again, and goes on afterwards", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  render(<ReviewView />);
  await screen.findByRole("heading", { name: "Is this the right tax amount?" });
  reply = () => {
    found = { invoices: [invoice], status: "processing", complete: false };
    state = { status: "processing" };
    return Response.json({ detail: "changed" }, { status: 409 });
  };
  await press("y");
  await screen.findByRole("heading", { name: /^Questions come/ });
  // This page had stopped looking at the file, because it was finished.
  found = { invoices: [invoice] };
  state = {};
  await lookAgain();
  expect(await screen.findByRole("heading", { name: "Is this the right tax amount?" })).toBeDefined();
});

test("begins by itself without taking the focus from All values", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  found = { invoices: [invoice], status: "processing", complete: false };
  state = { status: "processing" };
  render(<ReviewView />);
  const waiting = await screen.findByRole("heading", { name: /^Questions come/ });
  // It takes the focus just after it appears, so also from a value that was reached sooner.
  await waitFor(() => expect(document.activeElement).toBe(waiting));
  const total = screen.getByRole("button", { name: /Total/, hidden: true });
  document.querySelector("details")!.open = true;
  const other = screen.getByRole("button", { name: /Tax/ });
  other.focus();
  found = { invoices: [invoice] };
  state = {};
  await lookAgain();
  await screen.findByRole("heading", { name: "Is this the right tax amount?" });
  expect(document.activeElement).toBe(other);
  // Choosing a value there still moves to its question.
  total.focus();
  fireEvent.click(total);
  expect(document.activeElement).toBe(group());
});

test("stops asking when the file is read again, also when the answer still works", async () => {
  render(<ReviewView />);
  await screen.findByRole("heading", { name: "Is this the right tax amount?" });
  const accept = reply;
  reply = (body) => {
    const response = accept(body);
    // The old invoices stay while the file is read again.
    found = { ...found, status: "processing", complete: false };
    state = { status: "processing" };
    return response;
  };
  await press("y");
  await screen.findByRole("heading", { name: /^Questions come/ });
});

test("begins by itself also when the connection drops at that moment", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  found = { invoices: [invoice], status: "processing", complete: false };
  state = { status: "processing" };
  render(<ReviewView />);
  await screen.findByRole("heading", { name: /^Questions come/ });
  found = { invoices: [invoice] };
  state = {};
  lost = 2;
  await lookAgain();
  // What was there stays.
  expect(screen.getByRole("heading", { name: /^Questions come/ })).toBeDefined();
  expect(screen.getByRole("status").textContent).toMatch(/Reconnecting…$/);
  expect(screen.queryByRole("alert")).toBeNull();
  await act(() => vi.advanceTimersByTimeAsync(3100));
  expect(await screen.findByRole("heading", { name: "Is this the right tax amount?" })).toBeDefined();
  expect(screen.getByRole("status").textContent).toBe("2 questions left");
});

const at = (page: number, value: Value, top = 0.2): Value => ({
  ...value,
  place: { kind: "page", page, box: { ...box, top } },
});
const onPage = (id: string, page: number, total: Value): Invoice => ({
  ...invoice,
  id,
  pages: [page],
  tax: at(page, good("1.00"), 0.1),
  total: at(page, total),
});

/** Begins to fix the total of page 2 while the file is being read. */
async function fixing(...pages: Invoice[]) {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  found = { invoices: pages, status: "processing", complete: false };
  state = { status: "processing" };
  render(<ReviewView />);
  await screen.findByRole("heading", { name: /^Questions come/ });
  fireEvent.click(screen.getByRole("button", { name: /Invoice 2, Total/, hidden: true }));
  await press("e");
  const input = screen.getByLabelText<HTMLInputElement>(/^The right /);
  fireEvent.change(input, { target: { value: "95" } });
  return input;
}

test("a half-typed fix follows its value into the invoice it is joined with", async () => {
  const [first, second] = [onPage("a", 1, missing), onPage("b", 2, doubtful("950.00"))];
  const input = await fixing(first, second);
  found = { invoices: [{ ...first, id: "whole", revision: 7, pages: [1, 2], total: second.total }] };
  state = {};
  await lookAgain();
  await screen.findByText("1 question left");
  expect(screen.getByLabelText(/^The right /)).toBe(input);
  expect([input.value, document.activeElement]).toEqual(["95", input]);
  await act(async () => void fireEvent.submit(input));
  expect(sent).toEqual([
    [
      "PATCH",
      "/invoices/whole",
      { revision: 7, field: "total", line: null, action: "change", value: "95" },
    ],
  ]);
});

test("a half-typed fix never ends up on the value that took its place", async () => {
  const [first, second] = [onPage("a", 1, missing), onPage("b", 2, doubtful("950.00"))];
  await fixing(first, second);
  // The first one on page 2 is another invoice now, so it has the same key as before.
  const other = { ...second, id: "c", total: at(2, doubtful("12.00"), 0.7) };
  found = { invoices: [{ ...first, id: "whole", pages: [1] }, other] };
  state = {};
  await lookAgain();
  await screen.findByText("2 questions left");
  expect(screen.queryByLabelText(/^The right /)).toBeNull();
  await press("e");
  expect(screen.getByLabelText<HTMLInputElement>(/^The right /).value).toBe("12.00");
});

test("a value is only the same one when nothing else could be it", () => {
  const items = (...invoices: Invoice[]) =>
    itemsOf({ status: "done", complete: true, next: null, lost_corrections: [], invoices });
  const total = (list: ReturnType<typeof items>) => list.find((one) => one.field === "total")!;
  const before = total(items(onPage("a", 2, doubtful("950.00"))));

  const same = items(onPage("b", 2, good("950.00")));
  expect(sameValue(same, before)).toBe(total(same));
  // Another reading, another spot, two that fit, and one without a spot.
  expect(sameValue(items(onPage("b", 2, good("960.00"))), before)).toBeNull();
  expect(sameValue(items(onPage("b", 3, good("950.00"))), before)).toBeNull();
  expect(sameValue([...same, ...same], before)).toBeNull();
  const nowhere = (id: string) => items({ ...onPage(id, 2, missing), total: missing });
  expect(sameValue(nowhere("b"), total(nowhere("a")))).toBeNull();
});

test("opens at the value that the address names, also a confirmed one, then goes on as usual", async () => {
  address.query = "id=a&invoice=i&field=description&line=1";
  render(<ReviewView />);
  expect(await screen.findByRole("heading", { name: "Description" })).toBeDefined();
  await press("s");
  expect(screen.getByRole("heading", { name: "Is this the right tax amount?" })).toBeDefined();
});

test("a link to a shared supplier opens the one question, and one to a supplier opens it alone", async () => {
  found = { invoices: same("Bee Ltd", "Acme Ltd", "Acme Ltd") };
  address.query = "id=a&invoice=i2&field=same_supplier";
  const { unmount } = render(<ReviewView />);
  expect(await screen.findByRole("heading", { name: "Is this the right supplier for both invoices?" })).toBeDefined();
  unmount();
  address.query = "id=a&invoice=i2&field=supplier";
  render(<ReviewView />);
  expect(await screen.findByText(/Your answer here is only about this one/)).toBeDefined();
});

test("a value that is gone from the file leads to the first open one", async () => {
  address.query = "id=a&invoice=old&field=supplier";
  render(<ReviewView />);
  expect(await screen.findByRole("heading", { name: "Is this the right tax amount?" })).toBeDefined();
});

test("while the file is read, a chosen value comes before the one that the address names", async () => {
  address.query = "id=a&invoice=i&field=tax";
  found = { invoices: [invoice], status: "processing", complete: false };
  state = { status: "processing" };
  render(<ReviewView />);
  expect(await screen.findByRole("heading", { name: "Tax" })).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: /Total/, hidden: true }));
  expect(screen.getByRole("heading", { name: "Total" })).toBeDefined();
});

test("a value chosen while nothing is asked is shown, although the address names a gone one", async () => {
  address.query = "id=a&invoice=old&field=supplier";
  found = { invoices: [invoice], status: "processing", complete: false };
  state = { status: "processing" };
  render(<ReviewView />);
  await screen.findByRole("heading", { name: /^Questions come/ });
  fireEvent.click(screen.getByRole("button", { name: /Total/, hidden: true }));
  expect(screen.getByRole("heading", { name: "Total" })).toBeDefined();
});

/** Three invoices whose supplier nothing confirms, on pages of their own. */
function same(...names: string[]): Invoice[] {
  const checks = [
    { name: "label", result: "not_checked" as const, detail: "There is no label" },
    { name: "as_printed", result: "pass" as const, detail: null },
  ];
  return names.map((name, index) => ({
    ...invoice,
    id: `i${index + 1}`,
    revision: index + 4,
    tax: good("9.00"),
    total: good("949.00"),
    pages: [index + 1],
    supplier: {
      ...good(name),
      place: { kind: "page", page: index + 1, box },
      status: "needs_review",
      checks,
    },
  }));
}

test("asks once about a supplier that several invoices show, and says what the answer covers", async () => {
  found = { invoices: same("Acme Ltd", "ACME LTD", "Acme Ltd") };
  reply = (body) => {
    const [first, ...others] = (body.invoices as { id: string }[]).map(({ id }) => id);
    const settled = (found.invoices ?? []).map((one) => {
      if (one.id !== first && !others.includes(one.id)) return one;
      const decision = one.id === first ? { id: "d" } : { id: `d${one.id}`, because_of: "d" };
      const supplier: Value = { ...one.supplier, status: "confirmed", decision };
      return { ...one, supplier, revision: one.revision + 1 };
    });
    found = { invoices: settled };
    return Response.json(settled.filter(({ id }) => id !== "i2"));
  };
  render(<ReviewView />);
  await screen.findByRole("heading", { name: /^Is this the right supplier for / });
  expect(screen.getByRole("status").textContent).toBe("2 questions left");
  expect(group().textContent).toContain("Invoices 1 and 3");
  const covers = within(screen.getByRole("list", { name: "Your answer covers" }));
  expect(covers.getAllByRole("button").map((one) => one.textContent)).toEqual([
    "Invoice 1, page 1",
    "Invoice 3, page 3",
  ]);

  await press("y");
  expect(sent).toEqual([
    [
      "POST",
      "/documents/a/accept-supplier",
      { invoices: [{ id: "i1", revision: 4 }, { id: "i3", revision: 6 }] },
    ],
  ]);
  expect(screen.getByText("Invoices 1 and 3: “Acme Ltd” is settled")).toBeDefined();
  expect(group().textContent).toContain("Invoice 2");
  expect(group().textContent).toContain("ACME LTD");

  const row = (name: RegExp) => screen.getByRole("button", { name });
  expect(row(/^Invoice 1, Supplier/).textContent).toContain("Confirmed");
  expect(row(/^Invoice 3, Supplier/).textContent).toContain("Settled by your answer about invoice 1");
  expect(row(/^Invoice 3, Supplier/).textContent).not.toContain("Confirmed");
  fireEvent.click(row(/^Invoice 1, Supplier/));
  expect(group().textContent).toContain("Your answer also settled invoice 3");
});

test("one of several invoices can be looked at and fixed alone", async () => {
  found = { invoices: same("Acme Ltd", "Acme Ltd", "Acme Ltd") };
  reply = (body) => {
    const [first, second, third] = found.invoices as [Invoice, Invoice, Invoice];
    const supplier = { ...second.supplier, value: String(body.value), decision: { id: "d" } };
    const changed: Invoice = { ...second, supplier: { ...supplier, status: "confirmed" }, revision: 6 };
    found = { invoices: [first, changed, third] };
    return Response.json(changed);
  };
  render(<ReviewView />);
  await screen.findByRole("heading", { name: /^Is this the right supplier for / });
  expect(screen.queryByRole("button", { name: /change it/ })).toBeNull();
  // Looking at another one shows its page, and only then is it asked about alone.
  fireEvent.click(screen.getByRole("button", { name: "Invoice 2, page 2" }));
  expect(screen.getByText("Page 2")).toBeDefined();
  expect(await screen.findByTestId("mark")).toBeDefined();
  // The no is said, so only the right one is asked for. Taking it back leads to all of them.
  await press("e");
  expect(screen.getByRole("heading", { name: "What is the supplier?" })).toBeDefined();
  await press("Escape");
  expect(group().textContent).toContain("Invoices 1, 2 and 3");
  fireEvent.click(screen.getByRole("button", { name: /^No, not for invoice 2/ }));
  expect(group().textContent).toContain("Invoices 1 and 3 have the same name");
  expect(screen.getByRole("status").textContent).toBe("1 question left");

  expect(document.activeElement).toBe(screen.getByLabelText("The right supplier"));
  fireEvent.change(screen.getByLabelText(/^The right /), { target: { value: "Bee" } });
  await act(async () => void fireEvent.submit(document.querySelector("form") as HTMLFormElement));
  expect(sent.map(([method, path]) => [method, path])).toEqual([["PATCH", "/invoices/i2"]]);
  // Back to the question about the rest.
  expect(group().textContent).toContain("Invoices 1 and 3");
  expect(screen.getByRole("status").textContent).toBe("1 question left");
});

test("a joint question begins with the invoice that somebody came from", async () => {
  found = { invoices: same("Acme Ltd", "Acme Ltd", "Acme Ltd") };
  address.query = "id=a&invoice=i1&field=same_supplier&look=i2";
  render(<ReviewView />);
  await screen.findByRole("heading", { name: /^Is this the right supplier for all 3/ });
  expect(screen.getByText("Page 2")).toBeDefined();
  expect(screen.getByRole("button", { name: /^No, not for invoice 2/ })).toBeDefined();
});

test("small print is shown from near, and what somebody chose stays for the next invoice", async () => {
  const small = { left: 0.1, top: 0.2, right: 0.2, bottom: 0.21 };
  found = {
    invoices: same("Acme Ltd", "Acme Ltd").map((one, index) => ({
      ...one,
      supplier: { ...one.supplier, place: { kind: "page" as const, page: index + 1, box: small } },
    })),
  };
  render(<ReviewView />);
  const paper = () => screen.findByRole("region", { name: /^The page/ });
  const smaller = screen.findByRole("button", { name: "Make the page smaller" });
  expect((await paper()).dataset.fit).toBe("false");
  fireEvent.click(await smaller);
  expect((await paper()).dataset.fit).toBe("true");
  expect(((await smaller) as HTMLButtonElement).disabled).toBe(true);

  fireEvent.click(screen.getByRole("button", { name: "Invoice 2, page 2" }));
  expect(screen.getByText("Page 2")).toBeDefined();
  expect((await paper()).dataset.fit).toBe("true");
  fireEvent.click(screen.getByRole("button", { name: "Make the page larger" }));
  expect((await paper()).dataset.fit).toBe("false");
});

test("a supplier with any other doubt is a question of its own", () => {
  const [first, second, third] = same("Acme Ltd", "Acme Ltd", "Acme Ltd") as [Invoice, Invoice, Invoice];
  const wrong = { name: "two_readings", result: "fail" as const, detail: "OCR read Acne" };
  second.supplier.checks = [...(second.supplier.checks ?? []), wrong];
  third.supplier.checks = [];
  const items = itemsOf({
    status: "done",
    complete: true,
    next: null,
    lost_corrections: [],
    invoices: [first, second, third],
  });
  expect(items.filter((item) => item.together)).toEqual([]);
  expect(items.filter((item) => item.open).map((item) => item.where)).toEqual([
    "Invoice 1",
    "Invoice 2",
    "Invoice 3",
  ]);
});

test("changing an answer looks again at the invoices that it had settled", async () => {
  const [first, second] = same("Acme Ltd", "Acme Ltd") as [Invoice, Invoice];
  const settled = (one: Invoice, decision: Value["decision"]): Invoice => ({
    ...one,
    supplier: { ...one.supplier, status: "confirmed", decision },
  });
  found = {
    invoices: [settled(first, { id: "d" }), settled(second, { id: "e", because_of: "d" })],
  };
  reply = () => {
    const changed = settled(first, { id: "f" });
    changed.supplier.value = "Acme Inc";
    // The API has opened the other one, and answers with the one that was changed.
    found = { invoices: [changed, { ...second, revision: 9 }] };
    return Response.json(changed);
  };
  render(<ReviewView />);
  await screen.findByRole("heading", { name: "Everything is checked" });
  fireEvent.click(screen.getByRole("button", { name: /^Invoice 1, Supplier/ }));
  expect(group().textContent).toContain("you are asked about that one again");
  await press("e");
  await act(async () => void fireEvent.submit(document.querySelector("form") as HTMLFormElement));
  await waitFor(() => expect(screen.getByRole("status").textContent).toBe("1 question left"));
  await waitFor(() => expect(group().textContent).toContain("Invoice 2"));
});

const idea: Suggestion = {
  id: "s",
  field: "tax",
  line: null,
  value: "8.00",
  reason: "<b>Page 2</b> says 8.00",
  key_name: "Laptop",
};
const suggested = () => screen.queryByRole("region", { name: /^Suggested by an agent/ });

test("a suggestion is beside the question, as plain text, and no usual key takes it", async () => {
  found = { invoices: [{ ...invoice, suggestions: [idea] }] };
  render(<ReviewView />);
  await screen.findByRole("heading", { name: "Is this the right tax amount?" });
  await waitFor(() => expect(document.activeElement).toBe(group()));

  expect(suggested()?.textContent).toContain("with your key “Laptop”");
  expect(suggested()?.textContent).toContain("Read9.00Suggested8.00");
  expect(within(suggested() as HTMLElement).getByText("<b>Page 2</b> says 8.00")).toBeDefined();
  expect(screen.getByText("9.00", { selector: ".value" })).toBeDefined();
  expect(screen.getByRole("status").textContent).toBe("2 questions left");
  // Someone who presses Tab and Enter out of habit accepts what was read.
  const [first] = within(group()).getAllByRole("button");
  expect(first?.textContent).toContain("Yes, it's right");

  for (const key of ["Enter", " ", "u", "a"]) await press(key);
  expect(sent).toEqual([]);
  await press("y");
  expect(sent).toEqual([
    ["PATCH", "/invoices/i", { revision: 4, field: "tax", line: null, action: "accept" }],
  ]);
});

test("one click takes a suggestion, and the value says where it came from", async () => {
  found = { invoices: [{ ...invoice, suggestions: [idea] }] };
  const decision = { id: "d", suggested_by: "Laptop" };
  reply = () =>
    Response.json({
      ...invoice,
      revision: 5,
      tax: { ...good("8.00"), decision },
      suggestions: [],
    });
  render(<ReviewView />);
  const use = await screen.findByRole("button", { name: "Use this instead: 8.00" });
  await act(async () => use.click());

  const body = { revision: 4, field: "tax", line: null, action: "change", value: "8.00" };
  expect(sent).toEqual([["PATCH", "/invoices/i", { ...body, suggestion: "s" }]]);
  expect(screen.getByRole("heading", { name: "Is this the right total?" })).toBeDefined();
  expect(document.activeElement).toBe(group());
  expect(suggested()).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /^Tax/ }));
  expect(
    screen.getByText("You accepted what an agent with the key “Laptop” suggested"),
  ).toBeDefined();
});

test("dismissing a suggestion leaves the question open", async () => {
  found = { invoices: [{ ...invoice, suggestions: [idea, { ...idea, id: "t", value: null }] }] };
  render(<ReviewView />);
  const [first] = await screen.findAllByRole("button", { name: "Dismiss the suggestion" });
  await act(async () => first?.click());

  expect(sent).toEqual([["DELETE", "/suggestions/s", null]]);
  expect(suggested()?.textContent).toContain("Nothing is printed");
  expect(screen.getByText(/The suggestion is dismissed/)).toBeDefined();
  expect(screen.getByRole("heading", { name: "Is this the right tax amount?" })).toBeDefined();
  expect(screen.getByRole("status").textContent).toBe("2 questions left");
  expect(document.activeElement).toBe(group());
});

test("a suggestion that is gone is explained, and the value is shown as it is now", async () => {
  found = { invoices: [{ ...invoice, suggestions: [idea] }] };
  reply = () => {
    found = { invoices: [invoice] };
    return Response.json({ detail: "gone" }, { status: 409 });
  };
  render(<ReviewView />);
  const use = await screen.findByRole("button", { name: "Use this instead: 8.00" });
  await act(async () => use.click());
  expect((await screen.findByRole("alert")).textContent).toMatch(/changed in the meantime/);
  await waitFor(() => expect(suggested()).toBeNull());
});

test("nothing is suggested for a settled value, or while the file is being read", () => {
  const all = ["tax", "supplier"].map((field) => ({ ...idea, field }));
  const shown = (status: Results["status"]) =>
    itemsOf({
      status,
      complete: status === "done",
      next: null,
      lost_corrections: [],
      invoices: [{ ...invoice, suggestions: all }],
    })
      .filter((item) => item.suggestions?.length && (status !== "done" || item.open))
      .map((item) => item.name);
  expect(shown("done")).toEqual(["Tax"]);
  expect(shown("processing")).toEqual([]);
});

test("a suggestion for one of several same suppliers is only about that one", async () => {
  const name = (id: string): Invoice => ({
    ...invoice,
    id,
    pages: [Number(id)],
    tax: good("9.00"),
    total: good("950.00"),
    supplier: {
      ...good("Northwind"),
      status: "needs_review",
      checks: [{ name: "as_printed", result: "pass", detail: null }],
    },
  });
  const other = { ...idea, field: "supplier", value: "Northwind Ltd" };
  found = { invoices: [name("1"), { ...name("2"), suggestions: [other] }, name("3")] };
  render(<ReviewView />);
  await screen.findByText("Invoices 1, 2 and 3");
  expect(suggested()).toBeNull();
  expect(screen.getByText("An agent suggests something else for this:")).toBeDefined();

  reply = () => {
    const supplier = { ...good("Northwind Ltd"), decision: { id: "d", suggested_by: "Laptop" } };
    return Response.json({ ...name("2"), revision: 5, supplier, suggestions: [] });
  };
  await act(async () => screen.getByRole("button", { name: "Invoice 2, Supplier" }).click());
  await act(async () =>
    screen.getByRole("button", { name: "Use this instead: Northwind Ltd" }).click(),
  );

  expect(sent.map(([, path]) => path)).toEqual(["/invoices/2"]);
  // The rest is still one question.
  expect(screen.getByText("Invoices 1 and 3")).toBeDefined();
});

/** The one question about an invoice like this. */
function asked(more: Partial<Invoice>, title: string) {
  const fine = { tax: good("9.00"), total: good("949.00") };
  const invoices = [{ ...invoice, ...fine, ...more }, { ...invoice, ...fine, id: "other", pages: [3] }];
  const items = itemsOf({ status: "done", complete: true, next: null, lost_corrections: [], invoices });
  const [item] = items.filter((one) => one.open && !one.askedIn);
  if (!item) throw new Error(`Nothing is asked: ${title}`);
  return { ...wordingOf(item), which: whichOne(item) };
}

test("each kind of question says what to compare and what its answers do", () => {
  const open = { status: "needs_review" as const };
  expect(asked({ total: doubtful("950.00") }, "printed")).toEqual({
    question: "Is this the right total?",
    look: "Compare it with the marked spot on page 1.",
    typing: "Type it as it is printed at the marked spot on page 1.",
    yes: "Yes, it's right",
    no: "No, change it",
    which: "Invoice 1 from Northwind, page 1",
  });
  expect(asked({ total: { kind: "calculated", value: "949.00", ...open } }, "calculated")).toMatchObject({
    question: "No total is printed. Is this one right?",
    look: "Compare it with the other amounts on pages 1 and 2.",
  });
  expect(asked({ tax: { kind: "empty", reason: "not_printed", ...open } }, "nothing")).toMatchObject({
    question: "Is there really no tax amount on this invoice?",
    look: "Look for it on pages 1 and 2.",
    yes: "Yes, there is none",
    no: "No, type it in",
  });
  const sign: Value = { ...missing, reason: "unclear", printed: "$" };
  expect(asked({ currency: sign }, "unclear").question).toBe("What is the currency?");
  expect(asked({ invoice_date: missing }, "unreadable")).toMatchObject({
    question: "What is the invoice date?",
    yes: "Leave it empty",
    no: "Type it in",
    isTyping: true,
  });
  const joined = { name: "pages_joined", result: "fail" as const, detail: "Not certain" };
  expect(asked({ checks: [joined] }, "whole")).toMatchObject({
    question: "Is this invoice right as it is?",
    yes: "Yes, it's fine",
    no: null,
    onFilePage: true,
  });
  expect(asked({ line_items: missing }, "no lines")).toMatchObject({
    question: "Does this invoice really have no lines?",
    yes: "Yes, there are none",
    no: null,
    onFilePage: true,
  });
});

test("names no supplier while it asks whether that is the supplier", () => {
  expect(asked({ supplier: doubtful("Northwind") }, "supplier").which).toBe("Invoice 1, page 1");
});

test("typing in what couldn't be read is the main answer, and the keys stay the same", async () => {
  found = { invoices: [{ ...invoice, tax: missing }] };
  render(<ReviewView />);
  await screen.findByRole("heading", { name: "What is the tax amount?" });
  const buttons = within(group()).getAllByRole("button");
  expect(buttons.map((one) => [one.textContent, one.className])).toEqual([
    ["Type it in E", ""],
    ["Leave it empty Y", "plain"],
    ["Skip for now S", "aside"],
  ]);
  await press("e");
  expect(document.activeElement).toBe(screen.getByLabelText(/^The right /));
});

test("a doubt that can't be settled here leads to the page where it can", async () => {
  const joined = { name: "pages_joined", result: "fail" as const, detail: "Not certain" };
  found = { invoices: [{ ...invoice, checks: [joined] }] };
  render(<ReviewView />);
  const link = await screen.findByRole("link", { name: "Open the file" });
  expect(link.getAttribute("href")).toBe("/documents?id=a");
  expect(group().textContent).toContain("join or split them");
});
