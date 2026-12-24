"use client";

import { ClerkFailed, ClerkLoading, Show, SignInButton, UserButton } from "@clerk/react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { DemoNote, LeaveDemo, OpenDemo, useIsDemo } from "./demo";

const PAGES = [
  ["/", "Files"],
  ["/search", "Search"],
  ["/compare", "Compare"],
  ["/connect", "Agents"],
] as const;

/** The head of every page, and its content once the person is signed in. */
export function Frame({ children, wide = false }: { children: ReactNode; wide?: boolean }) {
  const here = usePathname();
  const isDemo = useIsDemo();
  return (
    <div className={wide ? "wide" : undefined}>
      <header>
        <Link href="/" className="brand">
          Careguide
        </Link>
        <Show when="signed-in">
          <nav>
            {PAGES.map(([path, name]) => (
              <Link key={path} href={path} aria-current={path === here ? "page" : undefined}>
                {name}
              </Link>
            ))}
          </nav>
          {isDemo ? <LeaveDemo /> : <UserButton />}
        </Show>
      </header>
      <main>
        <ClerkLoading>
          <p className="quiet">Loading…</p>
        </ClerkLoading>
        <ClerkFailed>
          <p role="alert">Sign-in couldn&apos;t load. Refresh the page to try again.</p>
        </ClerkFailed>
        <Show when="signed-out">
          <h1>Careguide</h1>
          <p>Upload invoices and check only what couldn&apos;t be confirmed.</p>
          <p className="ways-in">
            <OpenDemo />
            <SignInButton mode="modal" />
          </p>
          <p className="quiet">The demo has finished files to look at. It needs no account.</p>
        </Show>
        <Show when="signed-in">
          {isDemo && <DemoNote />}
          {children}
        </Show>
      </main>
    </div>
  );
}
