"use client";

import { type ReactNode, useCallback, useSyncExternalStore } from "react";

/**
 * Stands in for Clerk in the browser tests, see next.config.ts. The API there accepts these
 * tokens; the real one refuses them. The person is whoever the test put in the browser's storage.
 */
const API_URL = process.env.NEXT_PUBLIC_API_URL;

const never = () => () => {};
const usePerson = () => useSyncExternalStore(never, () => localStorage.getItem("person"), () => null);

export function useAuth() {
  const getToken = useCallback(async (): Promise<string> => {
    const person = localStorage.getItem("person") ?? "";
    const response = await fetch(`${API_URL}/e2e/token?person=${encodeURIComponent(person)}`);
    return response.json();
  }, []);
  return { getToken };
}

export function ClerkProvider({ children }: { children: ReactNode }) {
  return children;
}

export function Show({ when, children }: { when: "signed-in" | "signed-out"; children: ReactNode }) {
  return (usePerson() !== null) === (when === "signed-in") ? children : null;
}

export const ClerkLoading = () => null;
export const ClerkFailed = () => null;
/** For looking at the site by hand. */
export function SignInButton() {
  const signIn = () => {
    localStorage.setItem("person", "visitor");
    location.reload();
  };
  return (
    <button type="button" onClick={signIn}>
      Sign in
    </button>
  );
}
/** As narrow as Clerk's own button, so that the header fits a phone as it does on the live site. */
export const UserButton = () => (
  <span style={{ width: "1.75rem", overflow: "hidden", whiteSpace: "nowrap" }}>{usePerson()}</span>
);
