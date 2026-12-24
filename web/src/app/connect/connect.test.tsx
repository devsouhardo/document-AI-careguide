import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { type AccessKey, type AgentCall, AGENTS, setupOf } from "@/lib/agents";

import { ConnectView } from "./connect-view";

const auth = vi.hoisted(() => ({ getToken: async () => "their-token" }));
vi.mock("@clerk/react", () => ({ useAuth: () => auth }));

const SECRET = "the-new-key";
const laptop: AccessKey = {
  id: "a",
  name: "Laptop",
  access: "read_only",
  created_at: "2026-03-14T09:00:00Z",
  last_used_at: null,
};

let keys: AccessKey[];
let calls: AgentCall[];
let refuse: Response | null;
const sent: [string, string, unknown][] = [];

beforeEach(() => {
  keys = [];
  calls = [];
  refuse = null;
  sent.length = 0;
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const { pathname } = new URL(url);
    const method = init?.method ?? "GET";
    if (pathname === "/agent-calls") return Response.json(calls);
    if (method === "GET") return Response.json({ keys, most: 10 });
    sent.push([method, pathname, init?.body ? JSON.parse(String(init.body)) : null]);
    if (refuse) return refuse;
    if (method === "DELETE") {
      keys = [];
      return new Response(null, { status: 204 });
    }
    keys = [laptop];
    return Response.json({ ...laptop, key: SECRET }, { status: 201 });
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const make = (name = "Laptop") => {
  fireEvent.change(screen.getByLabelText("Name of the key"), { target: { value: name } });
  fireEvent.click(screen.getByRole("button", { name: "Connect Claude Code" }));
};

test("one press makes a key, copies the command, and forgets the key when the page is left", async () => {
  const clipboard = vi.fn(async () => {});
  vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { clipboard: { writeText: clipboard } }));
  const { unmount } = render(<ConnectView />);
  await screen.findByText("None yet.");

  make();
  const last = await screen.findByRole("region", { name: "Finish connecting “Laptop”" });
  expect(document.activeElement?.textContent).toContain("Finish connecting");
  expect(sent).toEqual([["POST", "/agent-keys", { name: "Laptop", access: "read_only" }]]);
  const command =
    "claude mcp remove --scope user careguide; " +
    "claude mcp add --transport http --scope user careguide http://localhost:8000/mcp " +
    `--header "Authorization: Bearer ${SECRET}"`;
  expect(last.textContent).toContain(command);
  expect(clipboard).toHaveBeenCalledExactlyOnceWith(command);
  expect(within(last).getByText("Copied")).toBeDefined();
  // The same by hand.
  expect(last.textContent).toContain(`"Authorization": "Bearer ${SECRET}"`);

  unmount();
  render(<ConnectView />);
  await screen.findByText("Laptop");
  expect(document.body.textContent).not.toContain(SECRET);
});

test("says by itself when the agent has made its first call", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  render(<ConnectView />);
  make();
  await screen.findByText("This page notices it by itself.");
  keys = [{ ...laptop, last_used_at: "2026-03-14T09:05:00Z" }];
  await vi.advanceTimersByTimeAsync(3100);
  expect(await screen.findByRole("heading", { name: "Connected" })).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Done" }));
  expect(document.body.textContent).not.toContain(SECRET);
  vi.useRealTimers();
});

test("each agent gets the key in the form it takes", () => {
  const { link: cursor } = setupOf("cursor", SECRET);
  const config = new URL(cursor ?? "").searchParams.get("config") ?? "";
  const headers = { Authorization: `Bearer ${SECRET}` };
  const url = "http://localhost:8000/mcp";
  expect(JSON.parse(atob(config))).toEqual({ url, headers });

  const { link: code } = setupOf("vs-code", SECRET);
  const about = JSON.parse(decodeURIComponent(code?.replace("vscode:mcp/install?", "") ?? ""));
  expect(about).toEqual({ name: "careguide", type: "http", url, headers });

  expect(setupOf("codex", SECRET).command).toContain(
    `http_headers = { Authorization = "Bearer ${SECRET}" }`,
  );
  expect(setupOf("gemini", SECRET).command).toContain(`--header "Authorization: Bearer ${SECRET}"`);
  for (const { id } of AGENTS) expect(setupOf(id, SECRET).text).toContain(SECRET);
});

test("a key is named after its agent, and the second one is counted", async () => {
  keys = [{ ...laptop, name: "Cursor", last_used_at: "2026-03-14T09:05:00Z" }];
  render(<ConnectView />);
  await screen.findByRole("button", { name: "Cancel key “Cursor”" });
  const name = () => (screen.getByLabelText("Name of the key") as HTMLInputElement).value;
  expect(name()).toBe("Claude Code");
  fireEvent.click(screen.getByRole("radio", { name: /^Cursor/ }));
  expect(name()).toBe("Cursor 2");
  expect(screen.getByRole("radio", { name: /^Cursor\s*Connected$/ })).toBeDefined();
  expect(screen.getByRole("button", { name: "Connect Cursor" })).toBeDefined();
});

test("cancelling a key takes it off the page, also the one just made", async () => {
  render(<ConnectView />);
  make();
  fireEvent.click(await screen.findByRole("button", { name: "Cancel key “Laptop”" }));

  await screen.findByText("“Laptop” is cancelled and no longer works");
  await screen.findByText("None yet.");
  expect(sent.at(-1)).toEqual(["DELETE", "/agent-keys/a", null]);
  expect(document.body.textContent).not.toContain(SECRET);
  expect(document.activeElement?.textContent).toBe("Your keys");
});

test("says why no key was made, and shows none", async () => {
  refuse = Response.json({ detail: "You can have 10 keys. Cancel one first" }, { status: 409 });
  render(<ConnectView />);
  make();

  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toBe("You can have 10 keys. Cancel one first");
  expect(screen.queryByRole("region", { name: /^Finish connecting/ })).toBeNull();
});

test("asks once for two clicks, and says that a comparison is saved", async () => {
  render(<ConnectView />);
  expect(document.body.textContent).toContain("A comparison it makes is saved");
  expect(screen.getByRole("radio", { name: /^Full\s*Also upload files and suggest corrections/ })).toBeDefined();
  make();
  fireEvent.click(screen.getByRole("button", { name: "Connect Claude Code" }));
  await screen.findByRole("region", { name: /^Finish connecting/ });
  expect(sent).toHaveLength(1);
});

/** Much longer than `waitFor` takes to look again, or the next try could come before it did. */
const SOON = "0.3";
const later = (seconds: string) =>
  Response.json({ detail: "Too many requests" }, { status: 429, headers: { "Retry-After": seconds } });

test("waits its turn when there were too many requests, and makes one key", async () => {
  refuse = later(SOON);
  render(<ConnectView />);
  make();
  await waitFor(() => expect(sent).toHaveLength(1));
  const button = screen.getByRole("button", { name: "Connect Claude Code" });
  expect(button.getAttribute("aria-disabled")).toBe("true");
  fireEvent.click(button);
  refuse = null;

  await screen.findByRole("region", { name: /^Finish connecting/ });
  expect(sent).toHaveLength(2);
  expect(screen.queryByRole("alert")).toBeNull();
});

test("makes no key for somebody who left while it waited, but still cancels one", async () => {
  const wait = () => new Promise((done) => setTimeout(done, 500));
  refuse = later(SOON);
  const { unmount } = render(<ConnectView />);
  make();
  await waitFor(() => expect(sent).toHaveLength(1));
  unmount();
  refuse = null;
  await wait();
  expect(sent).toHaveLength(1);

  keys = [laptop];
  refuse = later(SOON);
  const again = render(<ConnectView />);
  fireEvent.click(await screen.findByRole("button", { name: "Cancel key “Laptop”" }));
  await waitFor(() => expect(sent).toHaveLength(2));
  again.unmount();
  refuse = null;
  await wait();
  expect(sent.at(-1)).toEqual(["DELETE", "/agent-keys/a", null]);
  expect(keys).toEqual([]);
});

test("lists the calls with how each one ended", async () => {
  const at = "2026-03-14T09:00:00Z";
  calls = [
    { key_name: "Laptop", tool: "get_invoice", outcome: "not_found", at },
    { key_name: "Laptop", tool: "search_invoices", outcome: "ok", at },
  ];
  render(<ConnectView />);

  const rows = within(await screen.findByRole("table")).getAllByRole("row");
  expect(rows).toHaveLength(3);
  expect(rows[1]?.textContent).toMatch(/Laptopget invoiceNot found$/);
  expect(rows[2]?.textContent).toMatch(/Laptopsearch invoicesAnswered$/);
});
