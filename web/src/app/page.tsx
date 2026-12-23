"use client";

import { ClerkFailed, ClerkLoading, Show, SignInButton, UserButton } from "@clerk/react";

import { Uploader } from "./upload/uploader";

export default function Home() {
  return (
    <>
      <header>
        <h1>Careguide</h1>
        <Show when="signed-in">
          <UserButton />
        </Show>
      </header>
      <main>
        <p>Upload invoices and check only what couldn&apos;t be confirmed.</p>
        <ClerkLoading>
          <p className="quiet">Loading…</p>
        </ClerkLoading>
        <ClerkFailed>
          <p role="alert">Sign-in couldn&apos;t load. Refresh the page to try again.</p>
        </ClerkFailed>
        <Show when="signed-out">
          <SignInButton mode="modal" />
        </Show>
        <Show when="signed-in">
          <Uploader />
        </Show>
      </main>
    </>
  );
}
