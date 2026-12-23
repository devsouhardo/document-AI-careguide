import type { NextConfig } from "next";

// Static files only: the site has no server of its own and talks to the API.
const config: NextConfig = {
  output: "export",
  // Stops `next dev` writing web/AGENTS.md. CLAUDE.md holds the instructions for agents.
  agentRules: false,
  experimental: { agentUpgrade: false },
};

export default config;
