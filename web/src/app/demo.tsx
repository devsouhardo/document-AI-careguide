"use client";

import { SignOutButton, useSignIn, useUser } from "@clerk/react";
import { useState } from "react";

import { sayWhy, useApi } from "@/lib/api";

/** The account that anyone may open. Without it there is no demo. See docs/demo.md. */
const EMAIL = process.env.NEXT_PUBLIC_DEMO_EMAIL;
/** Clerk's own code for its test addresses. It isn't a secret, and opens no other account. */
const CODE = "424242";

const FAILED = "The demo couldn't be opened. Try again, or sign in with your own account";

export function useIsDemo(): boolean {
  const { user } = useUser();
  return Boolean(EMAIL) && user?.primaryEmailAddress?.emailAddress === EMAIL;
}

/** Signs a visitor in to the demo, with nothing to fill in. */
export function OpenDemo() {
  const { signIn } = useSignIn();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  if (!EMAIL) return null;

  const open = async () => {
    setBusy(true);
    setProblem(null);
    const steps = [
      () => signIn.emailCode.sendCode({ emailAddress: EMAIL }),
      () => signIn.emailCode.verifyCode({ code: CODE }),
      () => signIn.finalize(),
    ];
    try {
      for (const step of steps) {
        const { error } = await step();
        if (error) throw error;
      }
    } catch {
      setProblem(FAILED);
      setBusy(false);
    }
  };
  return (
    <>
      <button type="button" onClick={open} disabled={busy}>
        {busy ? "Opening…" : "Open the demo"}
      </button>
      {problem && <p role="alert">{problem}</p>}
    </>
  );
}

/** Above every page of the demo: that others see it too, and the way back to the samples. */
export function DemoNote() {
  const api = useApi();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const reset = async () => {
    setBusy(true);
    setProblem(null);
    try {
      await api("/demo/reset", { method: "POST" });
      // The files are new ones now, so nothing on this page is true any more.
      location.replace("/");
    } catch (error) {
      setProblem(sayWhy(error));
      setBusy(false);
    }
  };
  return (
    <aside className="demo" aria-label="Demo">
      <p>
        This is a demo that everyone shares. Others see what you upload, and it starts over every day.
      </p>
      <button type="button" className="plain" onClick={reset} disabled={busy}>
        {busy ? "Starting over…" : "Start the demo over"}
      </button>
      {problem && <p role="alert">{problem}</p>}
    </aside>
  );
}

/** In place of Clerk's own button, which would offer to change the account for everyone. */
export function LeaveDemo() {
  return (
    <SignOutButton>
      <button type="button" className="plain">
        Leave
      </button>
    </SignOutButton>
  );
}
