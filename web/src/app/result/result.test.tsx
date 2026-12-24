import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import type { DocumentStatus, PageProgress } from "@/lib/documents";

import type { Invoice, Value } from "@/lib/results";

import { Result, type Start } from "./result";
import { useResults } from "./use-results";

const auth = vi.hoisted(() => ({ getToken: async () => "their-token" }));
vi.mock("@clerk/react", () => ({ useAuth: () => auth }));

afterEach(() => {
  start = undefined;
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

const page = (number: number, more: Partial<PageProgress> = {}): PageProgress => {
  return { page: number, state: "done", outcome: "used", detail: null, attempts: 0, ...more };
};

let start: Start | undefined;

function Whole({ pages, status }: { pages: PageProgress[]; status: DocumentStatus["status"] }) {
  const file: DocumentStatus = {
    id: "a",
    filename: "a.pdf",
    status,
    page_count: pages.length || null,
    created_at: "2026-03-14T09:30:05Z",
    error: null,
    to_review: 0,
    kept_until: "2026-07-08T12:00:00Z",
    pages,
    attempts: 0,
    can_read_again: false,
  };
  return <Result file={file} results={useResults("a", "1")} start={start} />;
}

const show = (pages: PageProgress[] = [page(1)], status: DocumentStatus["status"] = "done") =>
  render(<Whole pages={pages} status={status} />);

function answer(status: number, body: object, pages?: PageProgress[]) {
  const complete = (body as { complete?: boolean }).complete !== false;
  const whole = { status: complete ? "done" : "processing", lost_corrections: [], ...body };
  vi.stubGlobal("fetch", async (url: string) =>
    url.endsWith("/image")
      ? Response.json({ url: "https://pictures/1", width: 210, height: 297 })
      : new Response(JSON.stringify(whole), { status }),
  );
  show(pages, complete ? "done" : "processing");
}
const open = (name: RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const field = (name: string) => screen.getByText(name, { selector: "dt" }).nextElementSibling?.textContent;

test("shows values, and says why one is empty instead of showing a zero", async () => {
  answer(200, { complete: true, invoices: [invoice], next: null });

  await screen.findByRole("region", { name: "Invoice 1" });
  expect(field("Total")).toBe("10.50");
  expect(field("Tax")).toBe("Not printed");
  expect(field("Date")).toBe("Unclear: 03/04/2026");
  expect(field("Subtotal")).toBe("Not printed");
  const doubts = within(screen.getAllByRole("list").at(-1) as HTMLElement).getAllByRole("listitem");
  expect(doubts.map((one) => one.textContent)).toEqual([
    "Subtotal: The AI gave 9.00",
    "Number, Date, Supplier, Customer, Currency, Tax, Total and Lines: Not confirmed yet",
  ]);
  const cells = within(screen.getByRole("table")).getAllByRole("cell");
  expect(cells.map((cell) => cell.textContent)).toEqual(["Paper", "2", "5.25", "10.50"]);
});

test("shows every invoice, also one without lines", async () => {
  answer(200, { complete: true, invoices: [invoice, { ...invoice, line_items: empty("not_printed") }], next: null });

  // Both are on the same page.
  await screen.findByRole("region", { name: "Invoice 2" });
  expect(screen.getAllByRole("table")).toHaveLength(1);
  expect(screen.getByText("No lines: Not printed")).toBeDefined();
});

test("says so when there is nothing to show", async () => {
  answer(200, { complete: true, invoices: [], next: null }, []);
  expect(await screen.findByText("No invoices found in this file.")).toBeDefined();
  cleanup();
  answer(409, { detail: "This file hasn't been read" });
  expect((await screen.findByRole("alert")).textContent).toBe("This file hasn't been read");
});

test("says about every page without an invoice why there is none", async () => {
  answer(200, { complete: true, invoices: [invoice], next: null }, [
    page(1),
    page(2, { outcome: "irrelevant", detail: "This page has no invoice" }),
    page(3, { outcome: "flagged", detail: "Nothing was found on it" }),
    page(4, { state: "failed", outcome: "failed", detail: "The AI didn't answer", attempts: 2 }),
  ]);

  await screen.findByRole("region", { name: "Invoice 1" });
  const pages = within(screen.getByRole("region", { name: "Pages" })).getAllByRole("listitem");
  expect(pages.map((item) => item.textContent)).toEqual([
    "Page 1NorthwindTo check",
    "Page 2No invoice",
    "Page 3No invoice",
    "Page 4Failed",
  ]);
  open(/^Page 2/);
  expect(screen.getByText("Page 2: This page has no invoice")).toBeDefined();
  expect(screen.queryByRole("region", { name: "Invoice 1" })).toBeNull();
  open(/^Page 3/);
  expect(screen.getByText("Page 3: Nothing was found on it")).toBeDefined();
  open(/^Page 4/);
  expect(screen.getByText("Page 4: The AI didn't answer (tried 2 times)")).toBeDefined();
});

test("marks the total, then what is pointed at, and goes to the page of what is pressed", async () => {
  const at = (value: string, number: number, top: number): Value => ({
    ...printed(value),
    status: "confirmed",
    place: { kind: "page", page: number, box: { left: 0.1, top, right: 0.2, bottom: top + 0.1 } },
  });
  const long = {
    ...invoice,
    pages: [1, 2],
    invoice_number: at("NW-1", 1, 0.1),
    customer: at("Clinic", 1, 0.3),
    total: at("10.50", 2, 0.5),
  };
  answer(200, { complete: true, invoices: [long], next: null }, [page(1), page(2)]);
  const button = (name: string) => screen.getByRole("button", { name });

  // The total is on the other page, so nothing is marked on this one.
  await screen.findByRole("img", { name: "Page 1 of the file" });
  expect(screen.queryByTestId("mark")).toBeNull();
  fireEvent.click(button("Clinic"));
  expect(screen.getByTestId("mark").style.top).toBe("30%");
  fireEvent.pointerEnter(button("NW-1"), { pointerType: "mouse" });
  expect(screen.getByTestId("mark").style.top).toBe("10%");
  fireEvent.pointerLeave(button("NW-1"));
  expect(button("Clinic").getAttribute("aria-pressed")).toBe("true");

  fireEvent.click(button("10.50"));
  await screen.findByRole("img", { name: "Page 2 of the file" });
  expect(screen.getByTestId("mark").style.top).toBe("50%");
});

test("opens at the value in the address, marks what waits first, and leads to its question", async () => {
  const at = (value: string, number: number, top: number, status: Value["status"]): Value => ({
    ...printed(value),
    status,
    place: { kind: "page", page: number, box: { left: 0.1, top, right: 0.2, bottom: top + 0.1 } },
  });
  const one = (id: string, number: number): Invoice => ({
    ...invoice,
    id,
    pages: [number],
    ...{ invoice_number: at(id, number, 0.1, "confirmed"), invoice_date: at("2026-03-14", number, 0.2, "confirmed") },
    supplier: at("Northwind", number, 0.3, "confirmed"),
    customer: at("Clinic", number, 0.4, "needs_review"),
    total: at("10.50", number, 0.5, "confirmed"),
  });
  start = { invoice: "second", field: "invoice_number", line: null };
  answer(200, { complete: true, invoices: [one("first", 1), one("second", 2)], next: null }, [page(1), page(2)]);

  await screen.findByRole("img", { name: "Page 2 of the file" });
  expect(screen.getByTestId("mark").style.top).toBe("10%");
  // On a phone, all of its width is in sight until somebody asks for more.
  fireEvent.click(screen.getByRole("button", { name: "Make the page larger" }));
  const smaller = screen.getByRole("button", { name: "Make the page smaller" }) as HTMLButtonElement;
  expect(smaller.disabled).toBe(false);
  fireEvent.click(smaller);
  expect(smaller.disabled).toBe(true);
  const link = () => screen.getByRole("link", { name: "Check this invoice" }).getAttribute("href");
  expect(link()).toBe("/review?id=a&invoice=second&field=customer");

  open(/^Page 1/);
  await screen.findByRole("img", { name: "Page 1 of the file" });
  expect(screen.getByTestId("mark").style.top).toBe("40%");
  expect(link()).toBe("/review?id=a&invoice=first&field=customer");
});

test("lists the invoices of a spreadsheet, and shows the cell a value is from", async () => {
  const total = (value: string, cell: string): Value => {
    return { ...printed(value), place: { kind: "cell", sheet: "March", cell } };
  };
  const invoices = [
    { ...invoice, pages: [], total: total("1.00", "H2") },
    { ...invoice, pages: [], supplier: empty("not_printed"), total: total("2.00", "H3") },
  ];
  answer(200, { complete: true, invoices, next: null }, []);
  expect(await screen.findByText("Sheet “March”, cell H2")).toBeDefined();
  open(/^Invoice 2Supplier: Not printed/);
  expect(screen.getByText("Sheet “March”, cell H3")).toBeDefined();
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
    if (url.endsWith("/image")) return new Response(null, { status: 404 });
    const whole = { ...invoice, pages: [1, 2], checks: [{ result: "fail", detail: "Not certain" }] };
    return Response.json({ status: "done", lost_corrections: [], complete: true, invoices: split ? [invoice, { ...invoice, pages: [2] }] : [whole], next: null });
  });
  show([page(1), page(2)]);

  await screen.findByText("pages 1 and 2");
  expect(screen.getByText("Not certain")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Split before page 2" }));

  await screen.findByText("Invoice 1 of 2, page 1");
  open(/^Page 2/);
  expect(screen.getByText("Invoice 2 of 2, page 2")).toBeDefined();
  expect(screen.getByRole("button", { name: "Join with page 1" })).toBeDefined();
  expect(sent.map(([url, body]) => [new URL(url).pathname, body])).toEqual([
    ["/documents/a/pages/2/start", { choice: "split" }],
  ]);
});

test("fetches more than one hundred invoices in parts", async () => {
  vi.stubGlobal("fetch", async (url: string) => {
    const more = url.endsWith("?skip=100");
    return Response.json({
      status: "done",
      lost_corrections: [],
      complete: true,
      invoices: [invoice],
      next: more ? null : 100,
    });
  });
  show([]);
  expect(await screen.findByRole("button", { name: /^Invoice 2/ })).toBeDefined();
});

test("shows finished pages before the rest, without offering to join them yet", async () => {
  answer(200, { complete: false, invoices: [invoice, { ...invoice, pages: [2] }], next: null }, [
    page(1),
    page(2),
    page(3, { state: "reading", outcome: null }),
  ]);
  await screen.findByRole("region", { name: "Invoice 1" });
  // Nothing is asked about any value yet.
  expect(screen.queryByText("To check")).toBeNull();
  open(/^Page 3/);
  expect(screen.getByText("This page is being read.")).toBeDefined();
  open(/^Page 2/);
  const join = screen.getByRole<HTMLButtonElement>("button", { name: "Join with page 1" });
  expect(join.disabled).toBe(true);
});
