import { existsSync } from "node:fs";
import { loadEnvFile } from "node:process";

import type { NextConfig } from "next";

// Local settings live in one file for the whole repo. Variables that are already set win.
if (existsSync("../.env")) loadEnvFile("../.env");

const turbopack: NextConfig["turbopack"] = {
  rules: { "*.css": { loaders: ["@tailwindcss/turbopack"] } },
};

// The browser tests sign in without Clerk, and build into a folder that is never deployed.
const forTests: NextConfig = {
  distDir: ".next-e2e",
  turbopack: { ...turbopack, resolveAlias: { "@clerk/react": "./e2e/clerk.tsx" } },
};

// Static files only: the site has no server of its own and talks to the API.
const config: NextConfig = {
  output: "export",
  // Stops `next dev` writing web/AGENTS.md. CLAUDE.md holds the instructions for agents.
  agentRules: false,
  turbopack,
  experimental: { agentUpgrade: false },
  ...(process.env.E2E === "1" ? forTests : {}),
};

export default config;
