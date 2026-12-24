import { readFileSync } from "node:fs";
import path from "node:path";

import AxeBuilder from "@axe-core/playwright";
import { expect, test as base, type Page } from "@playwright/test";

const API = "http://localhost:8100";
const FILES = path.join(__dirname, "../../fixtures");

const TYPES: Record<string, string> = {
  ".pdf": "application/pdf",
  ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
};

/** A new person, signed in. Every test is another one, so tests can't see each other's files. */
export class Person {
  constructor(
    readonly name: string,
    readonly page: Page,
  ) {}

  signIn() {
    return this.page.addInitScript((name) => localStorage.setItem("person", name), this.name);
  }

  /** One step of a path. The report has its name and a screenshot of how it ended. */
  async step(name: string, body: () => Promise<void>) {
    await base.step(name, async () => {
      await body();
      const picture = base.info().outputPath(`${name}.png`);
      await this.page.screenshot({ path: picture });
      await base.info().attach(name, { path: picture });
    });
  }

  /** What this person's pages should do: wait until told otherwise, or fail. */
  async orders(orders: { hold?: number[]; fail?: number[] }) {
    const response = await this.page.request.put(`${API}/e2e/orders/${this.name}`, {
      data: orders,
    });
    if (!response.ok()) throw new Error(`The orders were refused: ${response.status()}`);
  }

  /** Everything about uploading is behind a button, or in sight when there are no files. */
  async openUpload() {
    const button = this.page.getByRole("button", { name: "Upload", exact: true });
    await expect(button.or(this.page.getByLabel("Choose files"))).toBeVisible();
    if (await button.isVisible()) await button.click();
  }

  /** Chooses files as a person would, on the page that is open. */
  async upload(...names: string[]) {
    const files = names.map((name) => ({
      name: path.basename(name),
      mimeType: TYPES[path.extname(name)] ?? "",
      buffer: readFileSync(path.join(FILES, name)),
    }));
    await this.openUpload();
    await this.page.getByLabel("Choose files").setInputFiles(files);
  }

  /** Uploads one file and waits on its page until it has been read. */
  async read(name: string) {
    await this.page.goto("/");
    await this.upload(name);
    await this.page.getByRole("link", { name: path.basename(name) }).click();
    // The list also says "Done", about files from before.
    await this.page.waitForURL(/\/documents\?/);
    await expect(this.page.getByText(/^(Done|Partly done)/)).toBeVisible();
  }
}

/** What a perfect reading of a test file finds, with the place of every value. */
export function answers(name: string): { invoices: Record<string, Answer>[] } {
  return JSON.parse(readFileSync(path.join(FILES, `${name}.answers.json`), "utf8"));
}

export interface Answer {
  kind: string;
  value?: string;
  place?: { page: number; box: Record<"left" | "top" | "right" | "bottom", number> };
}

export const test = base.extend<{ person: Person }>({
  person: async ({ page }, provide, info) => {
    const name = `person-${info.testId}-${info.repeatEachIndex}`;
    const person = new Person(name, page);
    await person.signIn();
    await provide(person);
  },
});

/** What a review still has to ask. */
export const left = (page: Page) => page.getByRole("status").filter({ hasText: "question" });
export const question = (page: Page) => page.locator("[role=group]");

export async function startReview(page: Page) {
  const start = page.getByRole("link", { name: /^Answer \d+ questions?$/ });
  await start.focus();
  await page.keyboard.press("Enter");
  await expect(question(page)).toBeFocused();
}

/** Answers with one key until nothing is left, looking at every question on the way. */
export async function clear(page: Page) {
  for (;;) {
    const before = await left(page).textContent();
    const [open] = before?.match(/\d+/) ?? ["0"];
    await expect(question(page)).toBeFocused();
    await page.keyboard.press("a");
    if (open === "1") break;
    await expect(left(page)).not.toHaveText(before ?? "");
  }
  await expect(page.getByRole("heading", { name: "Everything is checked" })).toBeFocused();
}

/** Nothing that keeps somebody out, and nothing that scrolls the whole page sideways. */
export async function isUsable(page: Page) {
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)])).toEqual([]);
  // Not `innerWidth`: on a phone that one grows with whatever is too wide.
  const beyond = () => document.documentElement.scrollWidth - document.documentElement.clientWidth;
  expect(await page.evaluate(beyond), "scrolls sideways").toBeLessThanOrEqual(0);
}

export { expect };
