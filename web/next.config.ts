import { existsSync } from "node:fs";
import { loadEnvFile } from "node:process";

import type { NextConfig } from "next";

// Local settings live in one file for the whole repo. Variables that are already set win.
if (existsSync("../.env")) loadEnvFile("../.env");

// Static files only: the site has no server of its own and talks to the API.
const config: NextConfig = {
  output: "export",
  // Stops `next dev` writing web/AGENTS.md. CLAUDE.md holds the instructions for agents.
  agentRules: false,
  experimental: { agentUpgrade: false },
};

export default config;
