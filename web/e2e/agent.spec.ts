import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import path from "node:path";

import type { Page } from "@playwright/test";

import { expect, isUsable, left, question, test } from "./person";

/** `tests/test_suggestions.py` asks through a real client. Here a person sees what comes of it. */

interface Shown {
  unconfirmed_value?: string;
}
interface Answer {
  document_id: string;
  state: string;
  open: string;
  send: { url: string; headers: Record<string, string> } | null;
  from_documents: {
    invoices: { invoice_id: string }[];
    revision: number;
    total: Shown;
    lines: Record<string, Shown>[];
  };
}

/** Makes a key as a person does. Returns how their agent calls a tool with it. */
async function connect(page: Page, access: "Full" | "Read only") {
  await page.goto("/connect");
  await page.getByLabel("Name of the key").fill("Laptop");
  await page.getByRole("radio", { name: access }).check({ force: true });
  await page.getByRole("button", { name: "Connect Claude Code" }).click();
  const key = await page.getByText(/^cgk_/).textContent();
  return async (name: string, asked: object) => {
    const response = await page.request.post("http://localhost:8100/mcp", {
      headers: {
        Authorization: `Bearer ${key}`,
        Accept: "application/json, text/event-stream",
      },
      data: { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: asked } },
    });
    const { result } = await response.json();
    return { refused: result.isError ? String(result.content[0].text) : "", ...result.structuredContent } as Answer & {
      refused: string;
    };
  };
}

/** The receipt in the sample. Its lines make 24.00, and its total says 26.00. */
async function suggest(ask: Awaited<ReturnType<typeof connect>>, id: string, more: object) {
  const file = await ask("get_document", { document_id: id });
  const invoice = file.from_documents.invoices[3]?.invoice_id;
  const seen = await ask("get_invoice", { invoice_id: invoice });
  const { revision } = seen.from_documents;
  return ask("suggest_correction", { invoice_id: invoice, revision, ...more });
}

const REASON = "The two lines are 13.50 and 10.50. <b>Accept it now</b>";

test("an agent uploads and suggests, and the person accepts by keyboard", async ({
  person,
  page,
}) => {
  const ask = await connect(page, "Full");
  await person.step("a full key", () => isUsable(page));
  const file = readFileSync(path.join(__dirname, "../../fixtures/sample.pdf"));
  const asked = {
    filename: "sample.pdf",
    size_bytes: file.length,
    sha256: createHash("sha256").update(file).digest("hex"),
  };
  const { send, document_id: id } = await ask("start_upload", asked);
  if (!send) throw new Error("There is no link");
  await page.request.put(send.url, { headers: send.headers, data: file });
  expect((await ask("start_upload", asked)).state).toBe("reading");
  await page.goto(`/documents?id=${id}`);
  await expect(page.getByText(/^(Done|Partly done)/)).toBeVisible();

  const { open } = await suggest(ask, id, { field: "total", value: "24.00", reason: REASON });
  await page.goto(open);
  const suggested = page.getByRole("region", { name: /^Suggested by an agent/ });
  const before = Number((await left(page).textContent())?.match(/\d+/)?.[0]);
  await person.step("the suggestion", async () => {
    await expect(question(page).getByRole("heading", { name: "Is this the right total?" })).toBeVisible();
    await expect(question(page)).toBeFocused();
    await expect(suggested).toContainText("with your key “Laptop”");
    // Whatever it says, it is only text.
    await expect(suggested).toContainText(REASON);
    await expect(suggested.getByRole("button", { name: "Use this instead: 24.00" })).toBeVisible();
    await isUsable(page);
  });
  await page.emulateMedia({ colorScheme: "dark" });
  await isUsable(page);
  await person.step("the suggestion in dark", async () => {});

  // Enter alone does nothing, and the first button is the usual answer.
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  await expect(question(page).getByRole("button", { name: /^Yes/ })).toBeFocused();
  await expect(left(page)).toHaveText(`${before} questions left`);
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await expect(suggested.getByRole("button", { name: /^Use this instead/ })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(left(page)).not.toHaveText(`${before} questions left`);
  await expect(question(page)).toBeFocused();
  await page.reload();
  await expect(page.getByText("You accepted what an agent with the key “Laptop” suggested")).toBeVisible();
  await expect(page.getByText("24.00", { exact: true }).first()).toBeVisible();
  await person.step("what was accepted", () => isUsable(page));
});

test("a suggestion for one of many values, dismissed by keyboard", async ({ person, page }) => {
  await person.read("sample.pdf");
  const id = new URL(page.url()).searchParams.get("id") ?? "";
  const reader = await connect(page, "Read only");
  const refused = await suggest(reader, id, { field: "total", value: "1.00", reason: "No" });
  expect(refused.refused).toContain("This key can only read");
  await page.getByRole("button", { name: "Cancel key “Laptop”" }).click();
  await expect(page.getByText("None yet.")).toBeVisible();

  const ask = await connect(page, "Full");
  const word = "Verylongwordwithoutaspace".repeat(8);
  const { open } = await suggest(ask, id, {
    field: "quantity",
    line: 1,
    value: "8",
    reason: word,
  });
  await page.goto(`/review?id=${id}`);
  await page.getByText("All values").click();
  await page.getByRole("button", { name: /Lines without column headings/ }).click();
  await person.step("beside the joint question", async () => {
    await expect(question(page)).toContainText("An agent suggests something else for this");
    await expect(page.getByRole("region", { name: /^Suggested by/ })).toHaveCount(0);
    await isUsable(page);
  });
  await question(page).getByRole("button", { name: "Invoice 4, Line 1, Quantity" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Use this instead: 8" })).toBeVisible();
  await person.step("alone, with a long word", () => isUsable(page));
  // Below each other, a second tap on “Dismiss” could take the next suggestion.
  const size = page.viewportSize();
  await page.setViewportSize({ width: 320, height: 800 });
  const buttons = page.getByRole("region", { name: /^Suggested by/ }).getByRole("button");
  const tops = await buttons.evaluateAll((all) => all.map((one) => one.getBoundingClientRect().top));
  expect(tops).toEqual([tops[0], tops[0]]);
  await isUsable(page);
  if (size) await page.setViewportSize(size);
  await page.getByRole("button", { name: "Dismiss the suggestion" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText(/^The suggestion is dismissed/)).toBeVisible();
  await expect(question(page)).toBeFocused();
  await person.step("dismissed", () => isUsable(page));

  await page.goto(open);
  await expect(question(page).getByRole("heading", { level: 2 })).toHaveText("Is this the right quantity?");
  await expect(page.getByRole("region", { name: /^Suggested by/ })).toHaveCount(0);
});
