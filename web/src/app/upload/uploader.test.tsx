import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { Uploader } from "./uploader";

const auth = vi.hoisted(() => ({ getToken: async () => "their-token" }));
vi.mock("@clerk/react", () => ({ useAuth: () => auth }));

/** Stands in for the browser's request to storage. Tests decide when and how each one ends. */
class FakeStorage {
  static requests: FakeStorage[] = [];
  static answer: ((request: FakeStorage) => void) | null = null;
  static sentTo(name: string) {
    return FakeStorage.requests.filter((request) => request.url.endsWith(`/${name}`));
  }
  url = "";
  status = 0;
  headers: Record<string, string> = {};
  upload: { onprogress?: (event: { loaded: number }) => void } = {};
  onload = () => {};
  onerror = () => {};
  onabort = () => {};
  onloadend = () => {};
  open(_method: string, url: string) {
    this.url = url;
  }
  setRequestHeader(name: string, value: string) {
    this.headers[name] = value;
  }
  send() {
    FakeStorage.requests.push(this);
    FakeStorage.answer?.(this);
  }
  finish(status: number) {
    this.status = status;
    this.onload();
    this.onloadend();
  }
  abort() {
    this.onabort();
    this.onloadend();
  }
}

type Reply = [status: number, body: unknown];
let begin: (name: string) => unknown;
let complete: (name: string) => Reply;

beforeEach(() => {
  FakeStorage.requests = [];
  FakeStorage.answer = (request) => request.finish(200);
  begin = (name) => ({
    id: name,
    upload: { url: `https://storage/${name}`, headers: { "X-A": "1" } },
  });
  complete = (name) => [200, { id: name, status: "done", page_count: 2, error: null }];
  vi.stubGlobal("XMLHttpRequest", FakeStorage);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      expect(new Headers(init.headers).get("Authorization")).toBe("Bearer their-token");
      const id = url.split("/")[4];
      const [status, body] = id
        ? complete(id)
        : [
            201,
            JSON.parse(String(init.body)).files.map((f: { filename: string }) => begin(f.filename)),
          ];
      return new Response(JSON.stringify(body), { status });
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function choose(...names: string[]) {
  const files = names.map((name) => new File([name], name));
  fireEvent.change(screen.getByLabelText("Choose files"), { target: { files } });
}

function state(name: string) {
  const row = screen.getByText(name).closest("li");
  if (!row) throw new Error(`no row for ${name}`);
  return within(row).getByRole("status").textContent;
}

test("one file that fails leaves the other four alone", async () => {
  FakeStorage.answer = (request) => request.finish(request.url.endsWith("3.pdf") ? 403 : 200);
  render(<Uploader />);
  choose("1.pdf", "2.pdf", "3.pdf", "4.pdf", "5.pdf");

  await waitFor(() => expect(screen.getAllByText("Done, 2 pages")).toHaveLength(4));
  expect(state("3.pdf")).toBe("The upload was interrupted. Try again");

  FakeStorage.answer = (request) => request.finish(200);
  fireEvent.click(screen.getByRole("button", { name: "Retry 3.pdf" }));
  await waitFor(() => expect(screen.getAllByText("Done, 2 pages")).toHaveLength(5));
});

test("files can be dropped, and each gets its own link and headers", async () => {
  render(<Uploader />);
  const target = screen.getByText("or drop them here").parentElement as HTMLElement;
  fireEvent.drop(target, {
    dataTransfer: { files: [new File(["a"], "a.pdf"), new File(["b"], "b.pdf")] },
  });

  await waitFor(() => expect(screen.getAllByText("Done, 2 pages")).toHaveLength(2));
  expect(FakeStorage.sentTo("a.pdf")).toHaveLength(1);
  expect(FakeStorage.sentTo("b.pdf")[0]?.headers).toEqual({ "X-A": "1" });
});

test("shows progress, and canceling one file stops only that one", async () => {
  FakeStorage.answer = null;
  render(<Uploader />);
  choose("a.pdf", "b.pdf");
  await waitFor(() => expect(FakeStorage.requests).toHaveLength(2));
  act(() => FakeStorage.sentTo("a.pdf")[0]?.upload.onprogress?.({ loaded: 2 }));
  expect(state("a.pdf")).toBe("40% sent");

  fireEvent.click(screen.getByRole("button", { name: "Cancel a.pdf" }));
  await waitFor(() => expect(state("a.pdf")).toBe("Canceled"));
  act(() => FakeStorage.sentTo("b.pdf")[0]?.finish(200));
  await waitFor(() => expect(state("b.pdf")).toBe("Done, 2 pages"));
  expect(screen.getByRole("button", { name: "Retry a.pdf" })).toBeDefined();
});

test("a file that is waiting its turn can be canceled", async () => {
  FakeStorage.answer = null;
  render(<Uploader />);
  choose("1.pdf", "2.pdf", "3.pdf", "4.pdf", "5.pdf", "6.pdf");
  await waitFor(() => expect(FakeStorage.requests).toHaveLength(5));
  expect(state("6.pdf")).toBe("Waiting");

  fireEvent.click(screen.getByRole("button", { name: "Cancel 6.pdf" }));
  expect(state("6.pdf")).toBe("Canceled");
  act(() => FakeStorage.requests.forEach((request) => request.finish(200)));
  await waitFor(() => expect(screen.getAllByText("Done, 2 pages")).toHaveLength(5));
  expect(FakeStorage.sentTo("6.pdf")).toHaveLength(0);
});

test("says so when the file was uploaded before, without offering a retry", async () => {
  begin = (filename) => ({ filename, error: "You already uploaded this file", duplicate_of: "x" });
  render(<Uploader />);
  choose("a.pdf");

  await waitFor(() => expect(state("a.pdf")).toBe("You already uploaded this file"));
  expect(screen.queryByRole("button", { name: "Retry a.pdf" })).toBeNull();
});

test("a file already in storage carries on after a lost answer", async () => {
  FakeStorage.answer = (request) => request.finish(412);
  render(<Uploader />);
  choose("a.pdf");

  await waitFor(() => expect(state("a.pdf")).toBe("Done, 2 pages"));
});

test.each<[string, Reply, string]>([
  [
    "a file that can't be read",
    [200, { status: "failed", error: "This file is locked" }],
    "This file is locked",
  ],
  [
    "pages that failed",
    [200, { status: "done", page_count: 5, error: "Partly done. Page 4 could not be read" }],
    "Partly done. Page 4 could not be read",
  ],
  [
    "a refusal",
    [503, { detail: "Processing can't start right now. Try again" }],
    "Processing can't start right now. Try again",
  ],
  ["an answer without a reason", [500, null], "Something went wrong. Try again"],
])("shows the reason for %s", async (_name, reply, words) => {
  complete = () => reply;
  render(<Uploader />);
  choose("a.pdf");

  await waitFor(() => expect(state("a.pdf")).toBe(words));
});

test("keeps looking until reading has finished", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const replies: Reply[] = [
    [200, { status: "processing" }],
    [200, { status: "processing" }],
    [200, { status: "done", page_count: 1, error: null }],
  ];
  complete = () => replies.shift() ?? [500, null];
  render(<Uploader />);
  choose("a.pdf");

  await waitFor(() => expect(state("a.pdf")).toBe("Reading"));
  await act(() => vi.advanceTimersByTimeAsync(4100));
  expect(state("a.pdf")).toBe("Done, 1 page");
  vi.useRealTimers();
});

test("a paused file says why, when it goes on, and that nothing is needed", async () => {
  complete = () => [
    200,
    {
      status: "processing",
      paused_until: "2026-07-02T07:00:00Z",
      paused_why: "Today's free AI readings are used up",
    },
  ];
  render(<Uploader />);
  choose("a.pdf");

  const until = new Date("2026-07-02T07:00:00Z").toLocaleString(undefined, {
    weekday: "short",
    hour: "numeric",
    minute: "2-digit",
  });
  const said = `Paused. Today's free AI readings are used up. It goes on by itself after ${until}`;
  await waitFor(() => expect(state("a.pdf")).toBe(said));
});
