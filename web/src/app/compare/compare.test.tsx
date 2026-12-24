import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import {
  type ComparedInvoice,
  type Comparison,
  type Finding,
  type InvoiceSeen,
  type Seen,
  texts,
} from "@/lib/comparisons";

import { CompareView } from "./compare-view";

const auth = vi.hoisted(() => ({ getToken: async () => "their-token" }));
const site = vi.hoisted(() => ({ query: "id=c", router: { push: vi.fn(), replace: vi.fn() } }));
vi.mock("@clerk/react", () => ({ useAuth: () => auth }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(site.query),
  useRouter: () => site.router,
}));

const seen = (value: string | null, status: Seen["status"] = "confirmed", page = 1): Seen => ({
  kind: value === null ? "empty" : "printed",
  value,
  printed: value,
  reason: value === null ? "not_printed" : null,
  status,
  place: value === null ? null : { kind: "page", page, box: null },
});
const invoice = (position: number, number: string | null = `A-${position}`): InvoiceSeen => ({
  position,
  invoice_number: seen(number),
  invoice_date: seen("2026-03-14"),
  supplier: seen("Acme"),
  total: seen("5.00", "confirmed", position),
});
const entry = (more: Partial<ComparedInvoice>): ComparedInvoice => ({
  status: "matched",
  left: invoice(1),
  right: invoice(1),
  differences: [],
  doubts: [],
  reasons: [],
  notes: [],
  not_compared: [],
  candidates: [],
  lines_compared: 0,
  lines: [],
  ...more,
});
const total: Finding = {
  field: "total",
  left: seen("372.60"),
  right: seen("327.6", "needs_review"),
  why: "Not confirmed on the right: No check has confirmed it",
};
const doubt: Finding = {
  ...total,
  field: "tax",
  left: seen("1.00"),
  right: seen("1.00", "needs_review"),
};

let found: Comparison;
let reply: () => Response;
const sent: [string, string, unknown][] = [];

function answer(invoices: ComparedInvoice[], more: Partial<Comparison> = {}): Comparison {
  const compared = invoices.filter((one) => one.left && one.right).length;
  return {
    id: "c",
    current: true,
    outdated: null,
    left: { document_id: "l", filename: "ours.pdf", unread: [] },
    right: { document_id: "r", filename: "list.xlsx", unread: [] },
    counts: { left: compared, right: compared, compared },
    invoices,
    decisions: [],
    ...more,
  };
}

beforeEach(() => {
  site.query = "id=c";
  site.router.push.mockClear();
  site.router.replace.mockClear();
  sent.length = 0;
  reply = () => Response.json(found);
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const { pathname, search } = new URL(url);
    if (init?.method) {
      sent.push([init.method, pathname, JSON.parse(String(init.body))]);
      return reply();
    }
    if (pathname === "/documents") {
      const file = (id: string, status = "done") => ({ id, filename: `${id}.pdf`, status });
      return search
        ? Response.json({ documents: [file("old")], next: null })
        : Response.json({ documents: [file("new"), file("busy", "processing")], next: "x" });
    }
    return Response.json(found);
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const everything = () => screen.queryByText(/Everything matches/);

test("says clearly that everything matches, with the number compared", async () => {
  found = answer([entry({}), entry({ left: invoice(2), right: invoice(2) })]);
  render(<CompareView />);
  await screen.findByText("2 invoices compared");
  expect(everything()?.textContent).toBe(
    "Everything matches. All 2 invoices are the same in both files, and every value is confirmed.",
  );
  expect(screen.getByText("The same (2)").closest("details")?.open).toBe(false);
});

test("a match says so when its numbers are written differently", async () => {
  const note = "The numbers are written differently: 1 and INV-001";
  found = answer([entry({ notes: [note] })]);
  render(<CompareView />);
  const [one] = await screen.findAllByRole("article");
  expect(one?.dataset.found).toBe("matched");
  expect(one?.textContent).toContain(note);
  // It is no doubt.
  expect(everything()).not.toBeNull();
});

const unread = { document_id: "l", filename: "ours.pdf", unread: ["Page 7: The AI didn't answer"] };
test.each<[string, ComparedInvoice[], Partial<Comparison>]>([
  ["one is unsure", [entry({}), entry({ status: "unsure", doubts: [doubt] })], {}],
  ["one is different", [entry({}), entry({ status: "different", differences: [total] })], {}],
  ["one is missing", [entry({}), entry({ status: "missing_right", right: null })], {}],
  ["a page wasn't read", [entry({})], { left: unread }],
  ["a column isn't there", [entry({ not_compared: ["customer"] })], {}],
  ["the files changed", [entry({})], { current: false, outdated: "The left file changed" }],
  ["there are no invoices", [], {}],
])("doesn't say that everything matches when %s", async (_, invoices, more) => {
  found = answer(invoices, more);
  render(<CompareView />);
  await screen.findByRole("heading", { name: "Comparison" });
  expect(everything()).toBeNull();
});

test("shows what differs first, then what is missing, then what is unsure", async () => {
  const at = (position: number) => ({ left: invoice(position), right: invoice(position) });
  found = answer(
    [
      entry({}),
      entry({ ...at(2), status: "unsure", doubts: [doubt] }),
      entry({ ...at(3), status: "unsure", differences: [total] }),
      entry({ status: "missing_right", left: invoice(4), right: null }),
      entry({ ...at(5), status: "different", differences: [{ ...total, why: null }] }),
    ],
    { left: unread },
  );
  render(<CompareView />);
  await screen.findByText("4 invoices compared");
  expect(screen.getAllByRole("heading", { level: 2 }).map((one) => one.textContent)).toEqual([
    "Different (1)",
    "In one file only (1)",
    "Unsure (2)",
    "The same (1)",
  ]);
  const entries = screen.getAllByRole("article");
  expect(entries.map((one) => within(one).getAllByText(/^A-\d$/)[0]?.textContent)).toEqual([
    "A-5",
    "A-4",
    // Among the unsure ones, a value that looks different comes first.
    "A-3",
    "A-2",
    "A-1",
  ]);
  expect(screen.getByRole("link", { name: "Check list.xlsx" }).getAttribute("href")).toBe(
    "/review?id=r",
  );
  // Everything on the left is confirmed, so checking it wouldn't help.
  expect(screen.queryByRole("link", { name: "Check ours.pdf" })).toBeNull();
  expect(screen.getByText("Page 7: The AI didn't answer")).toBeDefined();
});

test("the same amount is written the same way, and no digit is lost", () => {
  expect(texts(total)).toEqual({ left: "372.60", right: "327.60" });
  const big = "12345678901234567890.125";
  expect(texts({ ...total, left: seen(big), right: seen("5") })).toEqual({
    left: big,
    right: "5.000",
  });
  expect(texts({ ...total, left: seen(null) }).left).toBeNull();
  expect(texts({ ...total, field: "quantity", left: seen("1"), right: seen("1.5") }).left).toBe("1");
});

test("confirms and takes back which invoice it is, and shows what the API makes of it", async () => {
  const unsure = entry({ status: "unsure", differences: [total] });
  found = answer([unsure]);
  render(<CompareView />);
  const yes = await screen.findByRole("button", { name: "Yes, the same" });
  found = answer([unsure], { decisions: [{ left: 1, right: 1, same: true }] });
  await act(async () => yes.click());
  expect(sent).toEqual([["PUT", "/comparisons/c/decisions", { left: 1, right: 1, same: true }]]);
  expect(screen.getByText(/You said this is the same invoice/).textContent).toContain("stays unsure");
  expect(everything()).toBeNull();
  expect(screen.queryByRole("button", { name: "Yes, the same" })).toBeNull();
  expect(document.activeElement).toBe(screen.getByRole("heading", { name: /A-1/ }));

  await act(async () => screen.getByRole("button", { name: /^Undo/ }).click());
  expect(sent.at(-1)?.[2]).toEqual({ left: 1, right: 1, same: null });
});

test("asks about each candidate when several fit equally well", async () => {
  const alone = { status: "unsure" as const };
  found = answer([
    entry({ ...alone, left: null, right: invoice(4, "A-1"), candidates: [7] }),
    entry({ ...alone, left: invoice(7, "A-1"), right: null, candidates: [4, 5] }),
    entry({ ...alone, left: null, right: invoice(5, "A-1"), candidates: [7] }),
  ]);
  render(<CompareView />);
  const own = (await screen.findAllByRole("article")).find((one) =>
    within(one).queryByText("Which one is it on the right?"),
  );
  if (!own) throw new Error("Nothing is asked about the left one");
  const [, second] = within(own).getAllByRole("group", {
    name: "A-1, Acme, 2026-03-14, 5.00, Page 1",
  });
  if (!second) throw new Error("A candidate is missing");
  await act(async () => within(second).getByRole("button", { name: "This one" }).click());
  expect(sent.at(-1)?.[2]).toEqual({ left: 7, right: 5, same: true });

  // Asked from the other side, the left position still comes first.
  const [other] = screen.getAllByText("Which one is it on the left?");
  if (!other?.parentElement) throw new Error("Nothing is asked about the right one");
  const no = within(other.parentElement).getByRole("button", { name: "Not this one" });
  await act(async () => no.click());
  expect(sent.at(-1)?.[2]).toEqual({ left: 7, right: 4, same: false });
});

test("a choice that makes a match unfolds it, so that the focus can follow", async () => {
  const one = entry({ status: "unsure", right: null, candidates: [1, 2] });
  found = answer([one]);
  render(<CompareView />);
  const [yes] = await screen.findAllByRole("button", { name: "This one" });
  found = answer([entry({})], { decisions: [{ left: 1, right: 1, same: true }] });
  await act(async () => yes?.click());
  // A browser can't focus anything that is folded away.
  expect(screen.getByText("The same (1)").closest("details")?.open).toBe(true);
  expect(document.activeElement).toBe(screen.getByRole("heading", { name: /A-1/ }));
});

test("a refused decision says why and looks at the answer again", async () => {
  found = answer([entry({ status: "unsure", differences: [total] })]);
  render(<CompareView />);
  const no = await screen.findByRole("button", { name: "No, two invoices" });
  const why = "The right file was read again or corrected since";
  reply = () => Response.json({ detail: `${why}. Compare the files again` }, { status: 409 });
  found = answer(found.invoices, { current: false, outdated: why });
  no.focus();
  await act(async () => no.click());
  // Its button is gone, but it is still said at the same invoice, and the focus stays there.
  const alert = within(screen.getByRole("article")).getByRole("alert");
  expect(alert.textContent).toContain(why);
  expect(document.activeElement).toBe(screen.getByRole("heading", { name: /^A-1 / }));
  const outdated = await screen.findByRole("region", { name: "This comparison is out of date" });
  // Nothing can be decided about an old answer.
  expect(screen.queryByRole("button", { name: "No, two invoices" })).toBeNull();

  reply = () => Response.json({ ...found, id: "d" });
  await act(async () => within(outdated).getByRole("button", { name: "Compare again" }).click());
  expect(sent.at(-1)).toEqual([
    "POST",
    "/comparisons",
    { left_document_id: "l", right_document_id: "r" },
  ]);
  expect(site.router.replace).toHaveBeenCalledWith("/compare?id=d");
});

test("offers every file that has been read, and goes to the answer", async () => {
  site.query = "left=old";
  found = answer([]);
  render(<CompareView />);
  const left = await screen.findByLabelText<HTMLSelectElement>("Left file");
  expect(left.value).toBe("old");
  const right = screen.getByLabelText<HTMLSelectElement>("Right file");
  expect([...right.options].map((one) => [one.text, one.disabled])).toEqual([
    ["Choose a file", false],
    ["new.pdf", false],
    ["old.pdf", true],
  ]);
  fireEvent.change(right, { target: { value: "new" } });
  await act(async () => screen.getByRole("button", { name: "Compare" }).click());
  expect(sent).toEqual([
    ["POST", "/comparisons", { left_document_id: "old", right_document_id: "new" }],
  ]);
  expect(site.router.push).toHaveBeenCalledWith("/compare?id=c");
});

test("files with the same name are told apart by the time of their upload", async () => {
  site.query = "";
  const file = (id: string, filename: string, created_at: string) => ({
    ...{ id, filename, created_at },
    status: "done",
  });
  const documents = [
    file("a", "bills.pdf", "2026-03-14T09:30:05Z"),
    file("b", "bills.pdf", "2026-03-14T09:30:41Z"),
    file("c", "list.xlsx", "2026-03-14T09:30:41Z"),
  ];
  vi.stubGlobal("fetch", async () => Response.json({ documents, next: null }));
  render(<CompareView />);
  for (const side of ["Left file", "Right file"]) {
    const menu = await screen.findByLabelText<HTMLSelectElement>(side);
    const [, first, second, other] = [...menu.options].map((one) => one.text);
    expect(first).toMatch(/^bills\.pdf, uploaded .*2026.*:05/);
    expect(second).toMatch(/^bills\.pdf, uploaded .*2026.*:41/);
    expect(other).toBe("list.xlsx");
  }
});

test("someone else's comparison is no comparison", async () => {
  vi.stubGlobal("fetch", async () => Response.json({ detail: "Not found" }, { status: 404 }));
  render(<CompareView />);
  expect((await screen.findByRole("alert")).textContent).toBe("There is no such comparison.");
});

test("a malformed address is no comparison either", async () => {
  site.query = "id=c0ffee";
  vi.stubGlobal("fetch", async () =>
    Response.json({ detail: [{ msg: "Input should be a valid UUID" }] }, { status: 422 }),
  );
  render(<CompareView />);
  expect((await screen.findByRole("alert")).textContent).toBe("There is no such comparison.");
});

test("a line says that it fits several, also when its description isn't confirmed", async () => {
  const words = seen("Paper", "needs_review");
  const line = { line: 2, description: words, quantity: seen("1"), unit_price: seen("5.00") };
  const why = "Not confirmed on the left: No check has confirmed it";
  const reason = "It fits several lines equally well, or shares one on the right";
  found = answer([
    entry({
      status: "unsure",
      lines: [
        {
          status: "unsure",
          left: { ...line, amount: seen("5.00") },
          right: null,
          differences: [],
          doubts: [{ field: "description", left: words, right: null, why }],
          reasons: [reason],
        },
      ],
    }),
  ]);
  render(<CompareView />);
  expect(await screen.findByRole("rowheader", { name: "Line 2", hidden: true })).toBeDefined();
  expect(screen.getByRole("rowheader", { name: "Line 2, Description", hidden: true })).toBeDefined();
  expect(screen.getByText(reason)).toBeDefined();
  expect(screen.getByText(why)).toBeDefined();
});

test("every Undo names both invoices, also when all have the same number", async () => {
  found = answer(
    [
      entry({ status: "missing_right", left: invoice(1, "A-1"), right: null }),
      entry({ status: "missing_left", left: null, right: invoice(2, "A-1") }),
      entry({ status: "missing_left", left: null, right: invoice(3, "A-1") }),
    ],
    {
      decisions: [
        { left: 1, right: 2, same: false },
        { left: 1, right: 3, same: false },
      ],
    },
  );
  render(<CompareView />);
  const [left] = await screen.findAllByRole("article");
  if (!left) throw new Error("Nothing is shown");
  const names = within(left)
    .getAllByRole("button", { name: /^Undo/ })
    .map((one) => one.getAttribute("aria-label"));
  expect(names).toEqual([
    "Undo what you said about A-1, invoice 1 on the left and A-1, invoice 2 on the right",
    "Undo what you said about A-1, invoice 1 on the left and A-1, invoice 3 on the right",
  ]);
});

const many = (length: number, more: Partial<ComparedInvoice>) =>
  Array.from({ length }, (_, at) =>
    entry({ left: invoice(at + 1), right: invoice(at + 1), ...more }),
  );
const different = { status: "different" as const, differences: [{ ...total, why: null }] };

test("showing the rest of a long list goes on where it stopped", async () => {
  found = answer(many(60, different));
  render(<CompareView />);
  const more = await screen.findByRole("button", { name: "Show all 60" });
  expect(screen.getAllByRole("article")).toHaveLength(50);
  await act(async () => more.click());
  expect(screen.getAllByRole("article")).toHaveLength(60);
  expect(document.activeElement).toBe(screen.getByRole("heading", { name: /^A-51 / }));
});

test("a decision never hides the invoice in a long list", async () => {
  const last = { left: invoice(60), right: invoice(60) };
  const before = many(59, different);
  found = answer([...before, entry({ ...last, status: "unsure", differences: [total] })]);
  render(<CompareView />);
  const yes = await screen.findByRole("button", { name: "Yes, the same" });
  expect(screen.getByRole("button", { name: "Show all 59" })).toBeDefined();
  found = answer([...before, entry({ ...last, ...different })], {
    decisions: [{ left: 60, right: 60, same: true }],
  });
  await act(async () => yes.click());
  expect(document.activeElement).toBe(screen.getByRole("heading", { name: /^A-60 / }));
});

test("a failure is said beside the button, which can be pressed again", async () => {
  const two = { left: invoice(2), right: invoice(2) };
  const unsure = { status: "unsure" as const, differences: [total] };
  found = answer([entry(unsure), entry({ ...unsure, ...two })]);
  render(<CompareView />);
  const [, second] = await screen.findAllByRole("button", { name: "No, two invoices" });
  if (!second) throw new Error("The second one isn't asked about");
  reply = () => new Response("", { status: 503 });
  second.focus();
  await act(async () => second.click());
  const alert = screen.getByRole("alert");
  expect(alert.textContent).toBe("Something went wrong. Try again");
  expect(second.closest("[role=group]")?.contains(alert)).toBe(true);
  expect(document.activeElement).toBe(second);

  reply = () => Response.json(found);
  await act(async () => second.click());
  expect(screen.queryByRole("alert")).toBeNull();
  expect(sent).toHaveLength(2);
});

test("a cell is shown alone while the rest of its row can't be loaded", async () => {
  const right = { ...invoice(1), total: seen("327.60", "needs_review") };
  right.total.place = { kind: "cell", sheet: "Invoices", cell: "H4" };
  found = answer([entry({ right, status: "unsure", doubts: [{ ...total, right: right.total }] })]);
  Element.prototype.scrollTo = () => {};
  const real = fetch;
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    if (url.includes("/results")) throw new TypeError("Failed to fetch");
    return real(url, init);
  });
  render(<CompareView />);
  fireEvent.click(await screen.findByRole("button", { name: /327\.6/, hidden: true }));
  expect(await screen.findByText("Sheet “Invoices”, cell H4")).toBeDefined();
  expect(screen.queryByText("Loading the row…")).toBeNull();
});
