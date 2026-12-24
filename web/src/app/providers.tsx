"use client";

import { ClerkProvider } from "@clerk/react";
import { LucideProvider } from "lucide-react";
import { MotionConfig } from "motion/react";
import type { ReactNode } from "react";

const KEY = process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY;

export function Providers({ children }: { children: ReactNode }) {
  // A build without the key would only fail later, in the visitor's browser.
  if (!KEY) throw new Error("Set NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY. See .env.example.");
  return (
    <ClerkProvider publishableKey={KEY} afterSignOutUrl="/">
      <MotionConfig reducedMotion="user" transition={{ type: "spring", duration: 0.4, bounce: 0 }}>
        <LucideProvider size={16} strokeWidth={1.75}>
          {children}
        </LucideProvider>
      </MotionConfig>
    </ClerkProvider>
  );
}
