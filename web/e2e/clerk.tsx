"use client";

import { cloneElement, type ReactElement, type ReactNode, useCallback, useSyncExternalStore } from "react";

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

/** The demo account is the person `demo` here. */
export function useUser() {
  const person = usePerson();
  const emailAddress = person === "demo" ? process.env.NEXT_PUBLIC_DEMO_EMAIL : `${person}@example.com`;
  return { user: person === null ? null : { primaryEmailAddress: { emailAddress } } };
}

const done = async () => ({ error: null });
export function useSignIn() {
  const finalize = async () => {
    become("demo");
    return { error: null };
  };
  return { signIn: { emailCode: { sendCode: done, verifyCode: done }, finalize } };
}

function become(person: string | null) {
  if (person === null) localStorage.removeItem("person");
  else localStorage.setItem("person", person);
  location.reload();
}

export const SignOutButton = ({ children }: { children: ReactNode }) => (
  <span onClick={() => become(null)}>{children}</span>
);

export const ClerkLoading = () => null;
export const ClerkFailed = () => null;
/** For looking at the site by hand. */
/** Shows the button it is given, as Clerk's own does. */
export function SignInButton({ children }: { children: ReactElement<{ onClick?: () => void }> }) {
  return cloneElement(children, { onClick: () => become("visitor") });
}

/** As wide as Clerk's own button, which is a picture and doesn't shrink either. */
export const UserButton = () => (
  <span style={{ flex: "none", width: "1.75rem", overflow: "hidden", whiteSpace: "nowrap" }}>{usePerson()}</span>
);
