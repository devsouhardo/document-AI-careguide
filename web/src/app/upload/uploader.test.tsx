import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { Arriving } from "./arriving";
import { Upload } from "./upload-panel";
import { useUploads } from "./use-uploads";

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
/** The API may refuse a request before it looks at it. */
let refuse: () => Response | null;
/** What the API took, in order. */
const asked: string[] = [];
const onUploaded = vi.fn();

beforeEach(() => {
  onUploaded.mockClear();
  FakeStorage.requests = [];
  FakeStorage.answer = (request) => request.finish(200);
  begin = (name) => ({
    id: name,
    upload: { url: `https://storage/${name}`, headers: { "X-A": "1" } },
  });
  complete = (name) => [200, { id: name, status: "processing", error: null }];
  refuse = () => null;
  asked.length = 0;
  vi.stubGlobal("XMLHttpRequest", FakeStorage);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      expect(new Headers(init.headers).get("Authorization")).toBe("Bearer their-token");
      const refused = refuse();
      if (refused) return refused;
      const id = url.split("/")[4];
      asked.push(id ? `complete ${id}` : `begin ${JSON.parse(String(init.body)).files[0].filename}`);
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

/** As on the page of the files. */
function Uploader({ onUploaded, isOpen = true }: { onUploaded: () => void; isOpen?: boolean }) {
  const { uploads, add, cancel, retry } = useUploads(onUploaded);
  return (
    <>
      <Upload add={add} isOpen={isOpen} />
      <Arriving uploads={uploads} cancel={cancel} retry={retry} />
    </>
  );
}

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
  render(<Uploader onUploaded={onUploaded} />);
  choose("1.pdf", "2.pdf", "3.pdf", "4.pdf", "5.pdf");

  await waitFor(() => expect(onUploaded).toHaveBeenCalledTimes(4));
  expect(state("3.pdf")).toBe("The upload was interrupted. Try again");

  FakeStorage.answer = (request) => request.finish(200);
  fireEvent.click(screen.getByRole("button", { name: "Retry 3.pdf" }));
  await waitFor(() => expect(onUploaded).toHaveBeenCalledTimes(5));
});

test("files can be dropped, and each gets its own link and headers", async () => {
  render(<Uploader onUploaded={onUploaded} />);
  // Anywhere in the window, not only where it says so.
  const target = document.body;
  fireEvent.drop(target, {
    dataTransfer: { files: [new File(["a"], "a.pdf"), new File(["b"], "b.pdf")] },
  });

  await waitFor(() => expect(onUploaded).toHaveBeenCalledTimes(2));
  expect(FakeStorage.sentTo("a.pdf")).toHaveLength(1);
  expect(FakeStorage.sentTo("b.pdf")[0]?.headers).toEqual({ "X-A": "1" });
});

test("behind the button, dropped files wait until the warning was in sight", async () => {
  render(<Uploader onUploaded={onUploaded} isOpen={false} />);
  expect(screen.queryByText(/people at Google may see them/)).toBeNull();
  const drop = () =>
    fireEvent.drop(document.body, { dataTransfer: { files: [new File(["a"], "a.pdf"), new File(["b"], "b.pdf")] } });

  drop();
  expect(await screen.findByText(/people at Google may see them/)).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(asked).toEqual([]);

  drop();
  fireEvent.click(await screen.findByRole("button", { name: "Upload 2 files" }));
  await waitFor(() => expect(onUploaded).toHaveBeenCalledTimes(2));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
});

test("shows progress, and canceling one file stops only that one", async () => {
  FakeStorage.answer = null;
  render(<Uploader onUploaded={onUploaded} />);
  choose("a.pdf", "b.pdf");
  await waitFor(() => expect(FakeStorage.requests).toHaveLength(2));
  act(() => FakeStorage.sentTo("a.pdf")[0]?.upload.onprogress?.({ loaded: 2 }));
  expect(state("a.pdf")).toBe("40% sent");

  fireEvent.click(screen.getByRole("button", { name: "Cancel a.pdf" }));
  await waitFor(() => expect(state("a.pdf")).toBe("Canceled"));
  act(() => FakeStorage.sentTo("b.pdf")[0]?.finish(200));
  await waitFor(() => expect(screen.queryByText("b.pdf")).toBeNull());
  expect(screen.getByRole("button", { name: "Retry a.pdf" })).toBeDefined();
});

test("a file that is waiting its turn can be canceled", async () => {
  FakeStorage.answer = null;
  render(<Uploader onUploaded={onUploaded} />);
  choose("1.pdf", "2.pdf", "3.pdf", "4.pdf", "5.pdf", "6.pdf");
  await waitFor(() => expect(FakeStorage.requests).toHaveLength(5));
  expect(state("6.pdf")).toBe("Waiting");

  fireEvent.click(screen.getByRole("button", { name: "Cancel 6.pdf" }));
  expect(state("6.pdf")).toBe("Canceled");
  act(() => FakeStorage.requests.forEach((request) => request.finish(200)));
  await waitFor(() => expect(onUploaded).toHaveBeenCalledTimes(5));
  expect(FakeStorage.sentTo("6.pdf")).toHaveLength(0);
});

test("says so when the file was uploaded before, without offering a retry", async () => {
  begin = (filename) => ({ filename, error: "You already uploaded this file", duplicate_of: "x" });
  render(<Uploader onUploaded={onUploaded} />);
  choose("a.pdf");

  await waitFor(() => expect(state("a.pdf")).toBe("You already uploaded this file"));
  expect(screen.queryByRole("button", { name: "Retry a.pdf" })).toBeNull();
  expect(screen.getByRole("link", { name: "Open it" }).getAttribute("href")).toBe("/documents?id=x");
});

test("a file already in storage carries on after a lost answer", async () => {
  FakeStorage.answer = (request) => request.finish(412);
  render(<Uploader onUploaded={onUploaded} />);
  choose("a.pdf");

  await waitFor(() => expect(screen.queryByText("a.pdf")).toBeNull());
});

test.each<[string, Reply, string]>([
  [
    "a file that can't be read",
    [200, { status: "failed", error: "This file is locked" }],
    "This file is locked",
  ],
  [
    "a refusal",
    [503, { detail: "Processing can't start right now. Try again" }],
    "Processing can't start right now. Try again",
  ],
  ["an answer without a reason", [500, null], "Something went wrong. Try again"],
])("shows the reason for %s", async (_name, reply, words) => {
  complete = () => reply;
  render(<Uploader onUploaded={onUploaded} />);
  choose("a.pdf");

  await waitFor(() => expect(state("a.pdf")).toBe(words));
});

test("many files at once wait for a limit on requests, and none is lost or sent twice", async () => {
  let left = 7;
  let resets: ReturnType<typeof setTimeout> | undefined;
  const refused = vi.fn();
  refuse = () => {
    // A new minute starts a moment after this one is used up.
    resets ??= setTimeout(() => ((left = 7), (resets = undefined)), 20);
    if (left-- > 0) return null;
    refused();
    const headers = { "Retry-After": "0.02" };
    return Response.json({ detail: "Too many requests" }, { status: 429, headers });
  };
  const names = Array.from({ length: 40 }, (_, number) => `${number}.pdf`);
  render(<Uploader onUploaded={onUploaded} />);
  choose(...names);

  await waitFor(() => expect(onUploaded).toHaveBeenCalledTimes(40), { timeout: 4000 });
  expect(refused).toHaveBeenCalled();
  expect(asked.sort()).toEqual(names.flatMap((name) => [`begin ${name}`, `complete ${name}`]).sort());
  expect(FakeStorage.requests).toHaveLength(40);
  await waitFor(() => expect(screen.queryByRole("list", { name: "Uploads" })).toBeNull());
});

test("a file that waits for the limit can be canceled", async () => {
  refuse = () => new Response(null, { status: 429, headers: { "Retry-After": "60" } });
  render(<Uploader onUploaded={onUploaded} />);
  choose("a.pdf");
  await waitFor(() => expect(state("a.pdf")).toBe("Checking"));
  fireEvent.click(screen.getByRole("button", { name: "Cancel a.pdf" }));
  await waitFor(() => expect(state("a.pdf")).toBe("Canceled"));
});

test("a file that has arrived already isn't sent again", async () => {
  begin = (name) => ({ filename: name, id: name, upload: null, error: null });
  render(<Uploader onUploaded={onUploaded} />);
  choose("a.pdf");
  await waitFor(() => expect(onUploaded).toHaveBeenCalledOnce());
  expect(FakeStorage.requests).toHaveLength(0);
  expect(asked).toEqual(["begin a.pdf", "complete a.pdf"]);
});
