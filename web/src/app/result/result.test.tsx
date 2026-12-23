import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { type Invoice, Result, type Value } from "./result";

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
};

function answer(status: number, body: unknown) {
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify(body), { status }));
  render(<Result documentId="a" />);
}
const field = (name: string) => screen.getByText(name, { selector: "dt" }).nextElementSibling?.textContent;

test("shows values, and says why one is empty instead of showing a zero", async () => {
  answer(200, { invoices: [invoice] });

  await screen.findByRole("region", { name: "Invoice 1" });
  expect(field("Total")).toBe("10.50");
  expect(field("Tax")).toBe("Not printed");
  expect(field("Date")).toBe("Unclear: 03/04/2026");
  expect(field("Subtotal")).toBe("Not printedThe AI gave 9.00");
  const cells = within(screen.getByRole("table")).getAllByRole("cell");
  expect(cells.map((cell) => cell.textContent)).toEqual(["Paper", "2", "5.25", "10.50"]);
});

test("shows every invoice, also one without lines", async () => {
  answer(200, { invoices: [invoice, { ...invoice, line_items: empty("not_printed") }] });

  await screen.findByRole("heading", { name: "Invoice 2" });
  expect(screen.getAllByRole("table")).toHaveLength(1);
  expect(screen.getByText("No lines: Not printed")).toBeDefined();
});

test("says so when there is nothing to show", async () => {
  answer(200, { invoices: [] });
  expect(await screen.findByText("No invoices found in this file.")).toBeDefined();
  cleanup();
  answer(409, { detail: "This file hasn't been read" });
  expect((await screen.findByRole("alert")).textContent).toBe("This file hasn't been read");
});
