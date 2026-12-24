import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import type { AccessKey, AgentCall } from "@/lib/agents";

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
  fireEvent.click(screen.getByRole("button", { name: "Make a key" }));
};

test("a new key is shown, is in both setups, and is gone when the page is opened again", async () => {
  const { unmount } = render(<ConnectView />);
  await screen.findByText("None yet.");
  expect(document.body.textContent).toContain("Bearer YOUR_KEY");

  make();
  const notice = await screen.findByRole("region", { name: /Copy the key for “Laptop” now/ });
  expect(notice.textContent).toContain(SECRET);
  expect(document.activeElement?.textContent).toContain("Copy the key");
  expect(sent).toEqual([["POST", "/agent-keys", { name: "Laptop", access: "read_only" }]]);
  const setup = screen.getByRole("region", { name: "Set up your agent" });
  expect(setup.textContent).toContain(
    "claude mcp add --transport http --scope user careguide http://localhost:8000/mcp " +
      `--header "Authorization: Bearer ${SECRET}"`,
  );
  expect(setup.textContent).toContain(`"Authorization": "Bearer ${SECRET}"`);

  unmount();
  render(<ConnectView />);
  await screen.findByText("Laptop");
  expect(document.body.textContent).not.toContain(SECRET);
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
  expect(document.body.textContent).toContain("YOUR_KEY");
});

test("asks once for two clicks, and says that a comparison is saved", async () => {
  render(<ConnectView />);
  expect(document.body.textContent).toContain("A comparison it makes is saved");
  expect(screen.getByLabelText(/^Full\. It can also upload files and suggest corrections/)).toBeDefined();
  make();
  fireEvent.click(screen.getByRole("button", { name: "Make a key" }));
  await screen.findByRole("region", { name: /Copy the key/ });
  expect(sent).toHaveLength(1);
});

const later = (seconds: string) =>
  Response.json({ detail: "Too many requests" }, { status: 429, headers: { "Retry-After": seconds } });

test("waits its turn when there were too many requests, and makes one key", async () => {
  refuse = later("0.05");
  render(<ConnectView />);
  make();
  await waitFor(() => expect(sent).toHaveLength(1));
  const button = screen.getByRole("button", { name: "Make a key" });
  expect(button.getAttribute("aria-disabled")).toBe("true");
  fireEvent.click(button);
  refuse = null;

  await screen.findByRole("region", { name: /Copy the key/ });
  expect(sent).toHaveLength(2);
  expect(screen.queryByRole("alert")).toBeNull();
  expect(button.getAttribute("aria-disabled")).toBe("false");
});

test("makes no key for somebody who left while it waited, but still cancels one", async () => {
  const wait = () => new Promise((done) => setTimeout(done, 150));
  refuse = later("0.05");
  const { unmount } = render(<ConnectView />);
  make();
  await waitFor(() => expect(sent).toHaveLength(1));
  unmount();
  refuse = null;
  await wait();
  expect(sent).toHaveLength(1);

  keys = [laptop];
  refuse = later("0.05");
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
