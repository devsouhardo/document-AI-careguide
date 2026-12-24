"use client";

import { Popover } from "@base-ui/react/popover";
import { SignOutButton, useSignIn, useUser } from "@clerk/react";
import { Info, LogOut } from "lucide-react";
import { useState } from "react";

import { Morph } from "@/components/morph";
import { Button, buttonVariants } from "@/components/ui/button";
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
      <Button size="lg" onClick={open} disabled={busy}>
        <Morph>{busy ? "Opening…" : "Open the demo"}</Morph>
      </Button>
      {problem && <p role="alert">{problem}</p>}
    </>
  );
}

/** At the top of every page of the demo. Behind it: that others see it too, and the way to put it back. */
export function DemoLabel({ className }: { className?: string }) {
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
    <Popover.Root>
      <Popover.Trigger
        className={buttonVariants({ variant: "ghost", size: "sm", className })}
      >
        <Info aria-hidden="true" className="size-4 max-sm:hidden" />
        Shared demo
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Positioner align="end" sideOffset={6} className="z-30">
          <Popover.Popup
            aria-label="Demo"
            className="w-72 rounded-xl bg-card p-4 text-sm text-foreground shadow-sheet outline-none"
          >
            <p className="mt-0 mb-3">
              Everyone shares this demo. Others see what you upload, and it starts over every day.
            </p>
            <Button variant="outline" onClick={reset} disabled={busy} className="w-full">
              <Morph>{busy ? "Starting over…" : "Start the demo over"}</Morph>
            </Button>
            {problem && (
              <p role="alert" className="mt-3 mb-0 text-destructive">
                {problem}
              </p>
            )}
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}

/** In place of Clerk's own button, which would offer to change the account for everyone. */
export function LeaveDemo() {
  return (
    <SignOutButton>
      <Button variant="ghost" size="sm">
        <LogOut aria-hidden="true" />
        <span className="max-sm:sr-only">Leave</span>
      </Button>
    </SignOutButton>
  );
}
