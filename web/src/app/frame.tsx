"use client";

import { ClerkFailed, ClerkLoading, Show, SignInButton, UserButton } from "@clerk/react";
import { cn } from "cn";
import { Bot, Columns2, Files } from "lucide-react";
import { motion } from "motion/react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";

import { DemoLabel, LeaveDemo, OpenDemo, useIsDemo } from "./demo";
import { ThemeMenu } from "./theme-menu";

const PAGES = [
  ["/", "Files", Files],
  ["/compare", "Compare", Columns2],
  ["/connect", "Agents", Bot],
] as const;

const WIDTHS = { text: "max-w-3xl", list: "max-w-6xl", wide: "max-w-7xl", full: "" };

/**
 * The head of every page, and its content once the person is signed in.
 *
 * The links are at the top on a computer, and in reach of the thumb on a phone. While questions are
 * answered there, the whole screen belongs to them, and the way back is above the question.
 */
export function Frame({
  children,
  width = "text",
}: {
  children: ReactNode;
  width?: keyof typeof WIDTHS;
}) {
  const here = usePathname();
  const isDemo = useIsDemo();
  const isAnswering = here === "/review";
  // The way back is at the top of it, so on a phone the place below belongs to the file.
  const isInFile = here === "/documents";
  return (
    <>
      <header className={cn(isAnswering && "max-sm:hidden", "flex h-16 items-center justify-between px-4 sm:px-6 lg:sticky lg:top-0 lg:z-20 lg:h-14 lg:gap-8 lg:border-b lg:border-border lg:bg-background/85 lg:backdrop-blur-md")}>
        <Link
          href="/"
          className="flex items-center gap-2.5 rounded-lg font-semibold tracking-tight text-foreground no-underline"
        >
          <Logo />
          <span className={cn(isAnswering && "max-sm:sr-only", isDemo && "max-[26rem]:sr-only")}>Careguide</span>
        </Link>
        <Show when="signed-in">
          <nav
            className={cn(
              "flex lg:gap-1",
              isInFile && "max-lg:hidden",
              !isAnswering &&
                "max-lg:fixed max-lg:inset-x-4 max-lg:bottom-[calc(0.75rem+env(safe-area-inset-bottom))] max-lg:z-20 max-lg:gap-1 max-lg:rounded-2xl max-lg:bg-card max-lg:p-1 max-lg:shadow-sheet sm:max-lg:mx-auto sm:max-lg:max-w-md",
            )}
          >
            {PAGES.map(([path, name, Icon]) => (
              <Link
                key={path}
                href={path}
                aria-current={
                  path === here ? "page" : path === "/" && (isAnswering || isInFile) ? "true" : undefined
                }
                className={cn(
                  "relative isolate flex min-w-0 flex-1 flex-col items-center gap-0.5 rounded-xl py-1.5 text-xs font-medium text-muted-foreground no-underline transition-colors duration-150 hover:text-foreground aria-[current]:text-foreground lg:flex-none lg:flex-row lg:gap-2 lg:rounded-lg lg:px-3 lg:text-sm",
                  isAnswering && "max-lg:size-11 max-lg:flex-none max-lg:justify-center max-lg:p-0",
                )}
              >
                {path === here && (
                  <motion.span
                    layoutId="here"
                    className="absolute inset-0 -z-1 bg-muted"
                    style={{ borderRadius: 10 }}
                  />
                )}
                <Icon aria-hidden="true" className="size-5 flex-none lg:size-4" />
                <span className={cn("max-w-full truncate", isAnswering && "max-lg:sr-only")}>{name}</span>
              </Link>
            ))}
          </nav>
        </Show>
        <div className="ml-auto flex items-center gap-1">
          <Show when="signed-in">
            {isDemo && <DemoLabel className={isAnswering ? "max-lg:hidden" : undefined} />}
          </Show>
          <ThemeMenu />
          <Show when="signed-in">{isDemo ? <LeaveDemo /> : <UserButton />}</Show>
        </div>
      </header>
      <main
        className={cn(
          "mx-auto w-full px-4 pt-2 pb-[calc(var(--dock)+1.5rem)] sm:px-6 lg:pt-6 lg:pb-16",
          (isAnswering || isInFile) && "max-lg:pb-6",
          WIDTHS[width],
        )}
      >
        <ClerkLoading>
          <p className="quiet">Loading…</p>
        </ClerkLoading>
        <ClerkFailed>
          <p role="alert">Sign-in couldn&apos;t load. Refresh the page to try again.</p>
        </ClerkFailed>
        <Show when="signed-out">
          <Welcome />
        </Show>
        <Show when="signed-in">
          {children}
        </Show>
      </main>
    </>
  );
}

/** The same drawing as `icon.svg`, which is the icon of the browser's tab. */
function Logo() {
  return (
    <svg aria-hidden="true" viewBox="0 0 64 64" className="size-8 flex-none rounded-lg bg-brand text-brand-foreground">
      <g fill="none" stroke="currentColor" strokeWidth="5.5" strokeLinecap="round" strokeLinejoin="round">
        <path d="M34.8 14.9A18.5 18.5 0 1 0 47.3 41.7" />
        <path d="m23 32 8 8L52 17" />
      </g>
    </svg>
  );
}

function Welcome() {
  return (
    <div className="mx-auto grid min-h-[70dvh] max-w-md content-center justify-items-center text-center">
      <h1 className="m-0 text-4xl font-semibold tracking-tight sm:text-5xl">Careguide</h1>
      <p className="mt-4 mb-8 text-lg text-balance text-muted-foreground">
        Upload invoices and check only what couldn&apos;t be confirmed.
      </p>
      <div className="flex flex-wrap items-center justify-center gap-3">
        <OpenDemo />
        <SignInButton mode="modal">
          <Button variant="outline" size="lg">
            Sign in
          </Button>
        </SignInButton>
      </div>
      <p className="mt-6 mb-0 text-sm text-muted-foreground">
        The demo has finished files to look at. It needs no account.
      </p>
    </div>
  );
}
