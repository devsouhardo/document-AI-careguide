import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { type Sheet, Sheets } from "./sheets";

const auth = vi.hoisted(() => ({ getToken: async () => "their-token" }));
vi.mock("@clerk/react", () => ({ useAuth: () => auth }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("names every sheet and every row that was not used", async () => {
  const sheets: Sheet[] = [
    { name: "March", state: "used", why: null, rows_used: 1, rows_skipped: [{ row: 7, why: "The row is hidden" }] },
    { name: "Old", state: "hidden", why: "This sheet is hidden", rows_used: 0, rows_skipped: [] },
  ];
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify(sheets)));
  render(<Sheets documentId="a" />);

  expect(await screen.findByText(/1 row used/)).toBeDefined();
  expect(screen.getByText("1 row not used")).toBeDefined();
  expect(screen.getByText("Row 7: The row is hidden")).toBeDefined();
  expect(screen.getByText(/This sheet is hidden/)).toBeDefined();
});
