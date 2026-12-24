import { readFileSync } from "node:fs";

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import Home from "./page";

const person = vi.hoisted(() => {
  // Read when the page is loaded, as in a build.
  process.env.NEXT_PUBLIC_DEMO_EMAIL = "demo@example.com";
  return { signedIn: true, email: "ana@example.com", getToken: async () => "their-token" };
});
const signIn = vi.hoisted(() => ({
  emailCode: { sendCode: vi.fn(), verifyCode: vi.fn() },
  finalize: vi.fn(),
}));

vi.mock("next/navigation", async (original) => ({
  ...(await original<object>()),
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@clerk/react", () => ({
  ClerkFailed: () => null,
  ClerkLoading: () => null,
  Show: ({ when, children }: { when: string; children: ReactNode }) =>
    (when === "signed-in") === person.signedIn ? children : null,
  SignInButton: () => <button>Sign in</button>,
  SignOutButton: ({ children }: { children: ReactNode }) => children,
  UserButton: () => <button>Account</button>,
  useSignIn: () => ({ signIn }),
  useUser: () => ({ user: { primaryEmailAddress: { emailAddress: person.email } } }),
  useAuth: () => person,
}));

beforeEach(() => {
  person.signedIn = true;
  person.email = "ana@example.com";
  for (const step of [signIn.emailCode.sendCode, signIn.emailCode.verifyCode, signIn.finalize]) {
    step.mockReset().mockResolvedValue({ error: null });
  }
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("asks a visitor to sign in, and offers them no upload", () => {
  person.signedIn = false;
  render(<Home />);

  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Careguide");
  expect(screen.getByRole("button", { name: "Sign in" })).toBeDefined();
  expect(screen.queryByLabelText("Choose files")).toBeNull();
});

test("offers uploading to a signed-in person", async () => {
  vi.stubGlobal("fetch", async () => Response.json({ documents: [], next: null, kept_days: 7 }));
  render(<Home />);

  // With no files, there is nothing else to show.
  expect(await screen.findByLabelText("Choose files")).toBeDefined();
  expect(screen.queryByRole("button", { name: "Sign in" })).toBeNull();
});

test("opens the demo without asking for anything", async () => {
  person.signedIn = false;
  render(<Home />);
  fireEvent.click(screen.getByRole("button", { name: "Open the demo" }));

  await waitFor(() => expect(signIn.finalize).toHaveBeenCalledOnce());
  expect(signIn.emailCode.sendCode).toHaveBeenCalledWith({ emailAddress: "demo@example.com" });
});

test("says so when the demo can't be opened", async () => {
  person.signedIn = false;
  signIn.emailCode.verifyCode.mockResolvedValue({ error: new Error("locked") });
  render(<Home />);
  fireEvent.click(screen.getByRole("button", { name: "Open the demo" }));

  expect((await screen.findByRole("alert")).textContent).toMatch(/^The demo couldn't be opened/);
  expect(signIn.finalize).not.toHaveBeenCalled();
});

test("only the demo says that others see it, and offers no way to change the account", async () => {
  render(<Home />);
  expect(screen.queryByRole("button", { name: "Shared demo" })).toBeNull();
  expect(screen.getByRole("button", { name: "Account" })).toBeDefined();
  cleanup();

  person.email = "demo@example.com";
  render(<Home />);
  fireEvent.click(screen.getByRole("button", { name: "Shared demo" }));
  expect((await screen.findByRole("dialog", { name: "Demo" })).textContent).toMatch(/Others see/);
  expect(screen.getByRole("button", { name: "Start the demo over" })).toBeDefined();
  expect(screen.queryByRole("button", { name: "Account" })).toBeNull();
});

test.each([
  ["correct-invoices.pdf", "correct-invoices.pdf"],
  ["invoices-with-mistakes.pdf", "invoices-with-mistakes.pdf"],
  ["mixed-10-pages.pdf", "mixed-10.pdf"],
  ["orders-for-the-ai.pdf", "trap-text-for-the-ai.pdf"],
])("the sample %s is one of the drawn files", (sample, drawn) => {
  const read = (path: string) => readFileSync(new URL(path, `file://${process.cwd()}/`));
  expect(read(`public/samples/${sample}`).equals(read(`../fixtures/${drawn}`))).toBe(true);
});
