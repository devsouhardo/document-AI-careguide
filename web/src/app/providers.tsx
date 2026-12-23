"use client";

import { ClerkProvider } from "@clerk/react";
import type { ReactNode } from "react";

const KEY = process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY;

export function Providers({ children }: { children: ReactNode }) {
  // A build without the key would only fail later, in the visitor's browser.
  if (!KEY) throw new Error("Set NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY. See .env.example.");
  return (
    <ClerkProvider publishableKey={KEY} afterSignOutUrl="/">
      {children}
    </ClerkProvider>
  );
}
