import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import type { DocumentStatus, StoredDocument } from "@/lib/documents";

import { DocumentList } from "./document-list";
import { DocumentView } from "./document-view";

const auth = vi.hoisted(() => ({ getToken: async () => "their-token" }));
vi.mock("@clerk/react", () => ({ useAuth: () => auth }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams("id=a") }));

let replies: (() => Response)[];
const asked = vi.fn();
const sent: [string, unknown][] = [];
const LOST = () => {
  throw new TypeError("Failed to fetch");
};

/** Answers in this order, and with the last one from then on. */
function answers(...all: (() => Response)[]) {
  replies = all;
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  asked.mockClear();
  sent.length = 0;
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") {
      sent.push([new URL(url).pathname, JSON.parse(String(init.body))]);
      return Response.json(file, { status: 202 });
    }
    if (url.includes("/results")) {
      return Response.json({ complete: true, invoices: [], next: null });
    }
    asked(url);
    const reply = replies.length > 1 ? replies.shift() : replies[0];
    return reply?.() ?? LOST();
  });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const file: StoredDocument = {
  id: "a",
  filename: "a.pdf",
  status: "done",
  page_count: 2,
  created_at: "2026-03-14T09:30:05Z",
  error: null,
  to_review: 0,
};
const list = (documents: Partial<StoredDocument>[], next: string | null = null) => () =>
  Response.json({ documents: documents.map((one) => ({ ...file, ...one })), next });
const status = (one: Partial<DocumentStatus>) => () =>
  Response.json({ ...file, pages: [], attempts: 0, can_read_again: false, ...one });

test("says in words where every file is, and how much is left to check", async () => {
  const until = "2026-07-02T07:00:00Z";
  answers(
    list([
      { id: "1", filename: "1.pdf", to_review: 12 },
      { id: "2", filename: "2.pdf" },
      { id: "3", filename: "3.pdf", status: "processing" },
      {
        id: "4",
        filename: "4.pdf",
        status: "processing",
        paused_until: until,
        paused_why: "Today's free AI readings are used up",
      },
      { id: "5", filename: "5.pdf", error: "Partly done. Page 4 could not be read", to_review: 1 },
      { id: "6", filename: "6.pdf", status: "failed", error: "This file is locked" },
    ]),
  );
  render(<DocumentList />);

  const rows = within(await screen.findByRole("list", { name: "Your files" }));
  const when = new Date(until).toLocaleString(undefined, {
    weekday: "short",
    hour: "numeric",
    minute: "2-digit",
  });
  expect(rows.getAllByRole("listitem").map((row) => row.textContent)).toEqual([
    "1.pdfDone, 2 pages12 questions",
    "2.pdfDone, 2 pagesNothing to check",
    "3.pdfReading",
    `4.pdfPaused. Today's free AI readings are used up. It goes on by itself after ${when}`,
    "5.pdfPartly done. Page 4 could not be read1 question",
    "6.pdfThis file is locked",
  ]);
  expect(rows.getByRole("link", { name: "1.pdf" }).getAttribute("href")).toBe("/documents?id=1");
});

test("keeps looking while a file is being read, then stops", async () => {
  answers(list([{ status: "processing" }]), list([{ status: "processing" }]), list([{}]));
  render(<DocumentList />);
  await screen.findByText("Reading");
  await pass(4100);
  expect(screen.getByText("Done, 2 pages")).toBeDefined();
  await pass(60_000);
  expect(asked).toHaveBeenCalledTimes(3);
});

test("shows older files when asked", async () => {
  answers(list([{}], "a"), list([{ id: "b", filename: "b.pdf" }]));
  render(<DocumentList />);
  const more = await screen.findByRole("button", { name: "Show older files" });
  await act(async () => more.click());
  expect(await screen.findByRole("link", { name: "b.pdf" })).toBeDefined();
  expect(asked.mock.lastCall?.[0]).toMatch(/\/documents\?before=a$/);
  expect(screen.queryByRole("button", { name: "Show older files" })).toBeNull();
});

test("a lost connection keeps the last known state, says so, and recovers", async () => {
  const page = (state: "reading" | "done") => ({ page: 1, state, outcome: null, detail: null, attempts: 0 });
  answers(
    status({ status: "processing", pages: [page("reading")] }),
    LOST,
    () => new Response("", { status: 502 }),
    status({ pages: [page("done")] }),
  );
  render(<DocumentView />);
  await screen.findByText("Reading, 0 of 1 page finished");
  expect(screen.queryByText(/Reconnecting/)).toBeNull();

  await pass(2100);
  expect(screen.getByText("The connection was lost. Reconnecting…")).toBeDefined();
  expect(screen.getByText("Reading, 0 of 1 page finished")).toBeDefined();
  await pass(1100);
  expect(screen.getByText(/Reconnecting/)).toBeDefined();
  // The browser says the connection is back, so it doesn't sit out the wait.
  await act(async () => window.dispatchEvent(new Event("online")));
  expect(await screen.findByText("Done, 2 pages")).toBeDefined();
  expect(screen.queryByText(/Reconnecting/)).toBeNull();
});

test("shows each page in words, and why one failed", async () => {
  answers(
    status({
      status: "processing",
      pages: [
        { page: 1, state: "done", outcome: null, detail: null, attempts: 0 },
        { page: 2, state: "failed", outcome: null, detail: "The AI didn't answer", attempts: 5 },
        { page: 3, state: "reading", outcome: null, detail: null, attempts: 0 },
        { page: 4, state: "waiting", outcome: null, detail: null, attempts: 0 },
      ],
    }),
  );
  render(<DocumentView />);
  const progress = within(await screen.findByRole("region", { name: "Progress" }));
  expect(progress.getAllByRole("listitem").map((page) => page.textContent)).toEqual([
    "✓ Page 1Finished",
    "✕ Page 2Failed",
    "… Page 3Reading",
    "· Page 4Waiting",
  ]);
  expect(progress.getByText("Page 2: The AI didn't answer (tried 5 times)")).toBeDefined();
  expect(screen.getByText("Reading, 1 of 4 pages finished")).toBeDefined();
  expect(screen.getByText("Questions come when the whole file has been read.")).toBeDefined();
  expect(screen.queryByRole("link", { name: /Answer/ })).toBeNull();
});

test("says so when there is no such file", async () => {
  answers(() => Response.json({ detail: "Not found" }, { status: 404 }));
  render(<DocumentView />);
  expect((await screen.findByRole("alert")).textContent).toBe("There is no such file.");
});

const failed = (page: number) => ({
  page,
  state: "failed" as const,
  outcome: "failed" as const,
  detail: "The AI didn't answer",
  attempts: 1,
});

test.each([
  [[failed(3)], "Retry page 3"],
  [[failed(1), failed(3), failed(4)], "Retry pages 1, 3 and 4"],
  [[], "Try this file again"],
])("the retry button says what will run", async (pages, name) => {
  answers(
    status({ status: pages.length ? "done" : "failed", pages, can_read_again: true }),
    status({ status: "processing" }),
  );
  render(<DocumentView />);
  fireEvent.click(await screen.findByRole("button", { name }));
  // It looks again at once, and there is nothing to press while the file is being read.
  expect(await screen.findByText("Reading")).toBeDefined();
  expect(screen.queryByRole("button")).toBeNull();
  expect(sent).toEqual([["/documents/a/reprocess", { what: "failed", fresh: false }]]);
});

test("reads everything again, with fresh readings only when asked", async () => {
  answers(status({ can_read_again: true }));
  render(<DocumentView />);
  const all = { name: "Read all 2 pages again", hidden: true };
  fireEvent.click(await screen.findByRole("button", all));
  await pass(10);
  fireEvent.click(screen.getByRole("checkbox", { hidden: true }));
  fireEvent.click(screen.getByRole("button", all));
  await pass(10);
  expect(sent.map(([, body]) => body)).toEqual([
    { what: "all", fresh: false },
    { what: "all", fresh: true },
  ]);
});
