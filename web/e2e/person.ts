import { readFileSync } from "node:fs";
import path from "node:path";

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
      const picture = await this.page.screenshot();
      await base.info().attach(name, { body: picture, contentType: "image/png" });
    });
  }

  /** What this person's pages should do: wait until told otherwise, or fail. */
  async orders(orders: { hold?: number[]; fail?: number[] }) {
    const response = await this.page.request.put(`${API}/e2e/orders/${this.name}`, {
      data: orders,
    });
    if (!response.ok()) throw new Error(`The orders were refused: ${response.status()}`);
  }

  /** Chooses files as a person would, on the page that is open. */
  async upload(...names: string[]) {
    const files = names.map((name) => ({
      name: path.basename(name),
      mimeType: TYPES[path.extname(name)] ?? "",
      buffer: readFileSync(path.join(FILES, name)),
    }));
    await this.page.getByLabel("Choose files").setInputFiles(files);
  }

  /** Uploads one file and waits on its page until it has been read. */
  async read(name: string) {
    await this.page.goto("/");
    await this.upload(name);
    await this.page.getByRole("link", { name: path.basename(name) }).click();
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

export { expect };
