import { MCP_URL } from "./api";

/** A key that a person gave to an agent. docs/mcp.md explains the parts. */
export interface AccessKey {
  id: string;
  name: string;
  access: "read_only" | "full";
  created_at: string;
  last_used_at: string | null;
}

/** `key` is only in the answer that makes it. */
export type MadeKey = AccessKey & { key: string };

export interface AccessKeys {
  keys: AccessKey[];
  most: number;
}

export interface AgentCall {
  key_name: string;
  tool: string;
  outcome: "ok" | "not_found" | "wrong_input" | "refused" | "error";
  at: string;
}

export const OUTCOMES: Record<AgentCall["outcome"], string> = {
  ok: "Answered",
  not_found: "Not found",
  wrong_input: "Wrong input",
  refused: "Refused",
  error: "Failed",
};

/** What each agent needs to be told, checked against its own documentation. */
export function setups(key: string) {
  const headers = { Authorization: `Bearer ${key}` };
  return [
    {
      agent: "Claude Code",
      how: "Run this in a terminal. It then works in all your projects.",
      text:
        `claude mcp add --transport http --scope user careguide ${MCP_URL} ` +
        `--header "Authorization: ${headers.Authorization}"`,
    },
    {
      agent: "Cursor",
      how: "Add this to the file .cursor/mcp.json in your home folder.",
      text: JSON.stringify({ mcpServers: { careguide: { url: MCP_URL, headers } } }, null, 2),
    },
  ];
}
