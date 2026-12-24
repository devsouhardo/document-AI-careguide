import { appendFileSync } from "node:fs";

import { expect, type Page, test } from "@playwright/test";

import type { DocumentStatus } from "../../src/lib/documents";
import { limitReached } from "./outcome";

/** An account for this alone. Clerk's test addresses always have this code. */
const EMAIL = "live-check+clerk_test@example.com";
const CODE = "424242";
const NAME = "live-check.png";

/** Another total each time, so that no saved answer can pass for a new one. */
const cents = 10_000 + Math.floor(Math.random() * 90_000);
const TOTAL = (cents / 100).toFixed(2);

/** One page without any text of its own, so it needs OCR and then the AI. */
async function drawScan(page: Page): Promise<Buffer> {
  await page.setViewportSize({ width: 1000, height: 1300 });
  await page.setContent(`
    <body style="margin: 80px; font: 28px sans-serif; background: white; color: black">
      <h1>Harbour Lane Stationery</h1>
      <p>Invoice number: LC-${cents}</p>
      <p>Invoice date: 14 March 2026</p>
      <p>Bill to: Example Customer Ltd</p>
      <table style="width: 100%; margin-top: 60px; text-align: left">
        <tr><th>Description</th><th>Quantity</th><th>Unit price</th><th>Amount</th></tr>
        <tr><td>Paper</td><td>1</td><td>${TOTAL}</td><td>${TOTAL}</td></tr>
      </table>
      <p style="margin-top: 60px"><b>Total: EUR ${TOTAL}</b></p>
    </body>`);
  return page.screenshot();
}

async function signIn(page: Page) {
  await page.goto("/");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByLabel("Email address").fill(EMAIL);
  // The field is there before Clerk is ready for a code, and one that comes too early is refused.
  const ready = page.waitForResponse((one) => one.url().includes("/prepare_first_factor") && one.ok());
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await ready;
  await page.getByLabel(/verification code/i).pressSequentially(CODE);
}

/** Calls the API as the website does, with a fresh token. */
async function call<T>(page: Page, api: string, path: string, method = "GET"): Promise<T> {
  const token = await page.evaluate(() =>
    (window as unknown as { Clerk: { session: { getToken(): Promise<string> } } }).Clerk.session.getToken(),
  );
  const response = await page.request.fetch(`${api}${path}`, {
    method,
    headers: { Authorization: `Bearer ${token}` },
  });
  expect(response.ok(), `${method} ${path}: ${response.status()}`).toBe(true);
  return response.status() === 204 ? (undefined as T) : response.json();
}

async function removeAll(page: Page, api: string) {
  const { documents } = await call<{ documents: { id: string }[] }>(page, api, "/documents");
  for (const { id } of documents) await call(page, api, `/documents/${id}`, "DELETE");
}

/** Neither a pass nor a failure. The job after this one then stays skipped. */
function notChecked(why: string) {
  if (process.env.CI) console.log(`::warning title=The live site was not checked::${why}`);
  test.skip(true, `Not checked: ${why}`);
}

test("a new scan is read correctly on the live site", async ({ page, context }) => {
  const drawing = await context.newPage();
  const scan = await drawScan(drawing);
  await drawing.close();

  const listed = page.waitForResponse(
    (one) => new URL(one.url()).pathname === "/documents" && one.request().method() === "GET",
  );
  await signIn(page);
  const api = new URL((await listed).url()).origin;
  // What a run that was stopped has left.
  await removeAll(page, api);
  await page.reload();

  try {
    await page
      .getByLabel("Choose files")
      .setInputFiles({ name: NAME, mimeType: "image/png", buffer: scan });
    const arrived = page.getByRole("link", { name: NAME });
    const refused = page.getByRole("list", { name: "Uploads" }).getByRole("status");
    await expect(arrived.or(refused.filter({ hasText: /limit/ }))).toBeVisible();
    if (!(await arrived.isVisible())) {
      const why = limitReached({ error: await refused.textContent() });
      expect(why, "The upload was refused").not.toBeNull();
      return notChecked(why ?? "");
    }
    await arrived.click();
    await page.waitForURL(/\/documents\?id=/);
    const id = new URL(page.url()).searchParams.get("id");

    let file: DocumentStatus | undefined;
    await expect
      .poll(
        async () => {
          file = await call<DocumentStatus>(page, api, `/documents/${id}/status`);
          return file.status !== "processing" || limitReached(file) !== null;
        },
        { message: "The file was never finished", timeout: 5 * 60_000, intervals: [3000] },
      )
      .toBe(true);
    const why = limitReached(file ?? {});
    if (why) return notChecked(why);
    expect([file?.status, file?.error]).toEqual(["done", null]);

    const { invoices } = await call<{ invoices: { total: { value?: string } }[] }>(
      page,
      api,
      `/documents/${id}/results`,
    );
    expect(invoices.map((one) => Number(one.total.value))).toEqual([Number(TOTAL)]);
    await expect(page.getByText(/^Done/)).toBeVisible();
    await expect(page.getByText(TOTAL).first()).toBeVisible();
  } finally {
    await removeAll(page, api);
  }
  if (process.env.GITHUB_OUTPUT) appendFileSync(process.env.GITHUB_OUTPUT, "works=yes\n");
});
