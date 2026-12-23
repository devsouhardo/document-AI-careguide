import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import Home from "./page";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("shows the product name", () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}")));
  render(<Home />);

  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Careguide");
});

test.each([
  ["a working service", async () => new Response("{}"), "running"],
  ["a part that is down", async () => new Response("{}", { status: 503 }), "can't be reached"],
  ["no answer at all", async () => Promise.reject(new TypeError()), "can't be reached"],
])("says so for %s", async (_name, answer, words) => {
  vi.stubGlobal("fetch", vi.fn(answer));
  render(<Home />);

  expect((await screen.findByText(new RegExp(words))).getAttribute("role")).toBe("status");
});
