"use client";

import { ClerkFailed, ClerkLoading, Show, SignInButton, UserButton } from "@clerk/react";

import { ApiStatus } from "./api-status";

export default function Home() {
  return (
    <main>
      <h1>Careguide</h1>
      <p>Upload invoices and check only what couldn&apos;t be confirmed.</p>
      <ClerkLoading>
        <p>Loading…</p>
      </ClerkLoading>
      <ClerkFailed>
        <p role="alert">Sign-in couldn&apos;t load. Refresh the page to try again.</p>
      </ClerkFailed>
      <Show when="signed-out">
        <SignInButton mode="modal" />
      </Show>
      <Show when="signed-in">
        <UserButton />
        <ApiStatus />
      </Show>
    </main>
  );
}
