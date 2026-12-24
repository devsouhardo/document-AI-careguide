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

export type AgentId = "claude-code" | "cursor" | "vs-code" | "codex" | "gemini" | "other";

/** How an agent gets its key: by a link that opens it, by one command, or by hand. */
interface Way {
  id: AgentId;
  name: string;
  way: "link" | "command" | "hand";
  /** What to do once the link or the command has run. */
  then?: string;
}

export const AGENTS: Way[] = [
  { id: "claude-code", name: "Claude Code", way: "command", then: "Then start Claude Code. The first line may say that there was nothing to remove." },
  { id: "cursor", name: "Cursor", way: "link", then: "Cursor asks whether to install it. Say yes." },
  { id: "vs-code", name: "VS Code", way: "link", then: "VS Code asks whether to install it. Say yes, and start it there." },
  { id: "codex", name: "Codex", way: "command", then: "Then start Codex. The first line may say that there was nothing to remove." },
  { id: "gemini", name: "Gemini CLI", way: "command", then: "Then start Gemini CLI." },
  { id: "other", name: "Another agent", way: "hand" },
];

/** The agent that a key was made for, by the name the key was given. */
export function agentOf({ name }: Pick<AccessKey, "name">): Way | undefined {
  return AGENTS.find((agent) => agent.id !== "other" && name.startsWith(agent.name));
}

interface Setup {
  /** What a program opens, or what is pasted into a terminal. */
  link?: string;
  command?: string;
  /** The same by hand. */
  file: string;
  text: string;
}

/**
 * How each agent is connected. The commands were tried with the programs themselves, and the link
 * of Cursor is as its documentation says. docs/mcp.md has the details.
 *
 * Claude Code refuses a second server with the same name, and Codex can't read its file with one.
 * So both take an earlier one out first, whose key may be cancelled by now.
 */
export function setupOf(id: AgentId, key: string): Setup {
  const authorization = `Bearer ${key}`;
  const headers = { Authorization: authorization };
  const file = (more: object = {}) =>
    JSON.stringify({ mcpServers: { careguide: { ...more, url: MCP_URL, headers } } }, null, 2);
  switch (id) {
    case "claude-code":
      return {
        command:
          "claude mcp remove --scope user careguide; " +
          `claude mcp add --transport http --scope user careguide ${MCP_URL} ` +
          `--header "Authorization: ${authorization}"`,
        file: ".claude.json in your home folder",
        text: file({ type: "http" }),
      };
    case "cursor": {
      const config = btoa(JSON.stringify({ url: MCP_URL, headers }));
      return {
        link: `cursor://anysphere.cursor-deeplink/mcp/install?name=careguide&config=${encodeURIComponent(config)}`,
        file: ".cursor/mcp.json in your home folder",
        text: file(),
      };
    }
    case "vs-code": {
      const server = { type: "http", url: MCP_URL, headers };
      const about = JSON.stringify({ name: "careguide", ...server });
      return {
        link: `vscode:mcp/install?${encodeURIComponent(about)}`,
        file: ".vscode/mcp.json in your project. Keep it out of shared projects",
        text: JSON.stringify({ servers: { careguide: server } }, null, 2),
      };
    }
    case "codex": {
      const table = [
        "[mcp_servers.careguide]",
        `url = "${MCP_URL}"`,
        `http_headers = { Authorization = "${authorization}" }`,
      ];
      return {
        // `codex mcp add` can't take a header.
        command:
          "codex mcp remove careguide; " +
          `printf '\\n${table.join("\\n")}\\n' >> "\${CODEX_HOME:-$HOME/.codex}/config.toml"`,
        file: ".codex/config.toml in your home folder. On Windows, use this instead of the command",
        text: table.join("\n"),
      };
    }
    case "gemini":
      return {
        command:
          "gemini mcp add --transport http --scope user " +
          `--header "Authorization: ${authorization}" careguide ${MCP_URL}`,
        file: ".gemini/settings.json in your home folder",
        text: file({ type: "http" }),
      };
    case "other":
      return { file: "the MCP settings of your agent. Many take this form", text: file() };
  }
}
