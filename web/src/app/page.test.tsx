import { cleanup, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import Home from "./page";

const person = vi.hoisted(() => ({ signedIn: true, getToken: async () => "their-token" }));

vi.mock("@clerk/react", () => ({
  ClerkFailed: () => null,
  ClerkLoading: () => null,
  Show: ({ when, children }: { when: string; children: ReactNode }) =>
    (when === "signed-in") === person.signedIn ? children : null,
  SignInButton: () => <button>Sign in</button>,
  UserButton: () => null,
  useAuth: () => person,
}));

beforeEach(() => {
  person.signedIn = true;
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("asks a visitor to sign in, and calls nothing for them", () => {
  person.signedIn = false;
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  render(<Home />);

  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Careguide");
  expect(screen.getByRole("button", { name: "Sign in" })).toBeDefined();
  expect(fetch).not.toHaveBeenCalled();
});

test("calls the API with the person's token", async () => {
  const fetch = vi.fn<typeof globalThis.fetch>(async () => new Response("{}"));
  vi.stubGlobal("fetch", fetch);
  render(<Home />);
  await screen.findByText(/running/);

  const init = fetch.mock.calls[0]?.[1];
  expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer their-token");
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
