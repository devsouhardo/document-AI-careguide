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

afterEach(cleanup);

test("asks a visitor to sign in, and offers them no upload", () => {
  person.signedIn = false;
  render(<Home />);

  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Careguide");
  expect(screen.getByRole("button", { name: "Sign in" })).toBeDefined();
  expect(screen.queryByLabelText("Choose files")).toBeNull();
});

test("offers uploading to a signed-in person", () => {
  render(<Home />);

  expect(screen.getByLabelText("Choose files")).toBeDefined();
  expect(screen.queryByRole("button", { name: "Sign in" })).toBeNull();
});
