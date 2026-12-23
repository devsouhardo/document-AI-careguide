import { readFileSync } from "node:fs";
import path from "node:path";

import { test as base, type Page } from "@playwright/test";

const API = "http://localhost:8100";
const FILES = path.join(__dirname, "../../fixtures");

/** A new person, signed in. Every test is another one, so tests can't see each other's files. */
export class Person {
  constructor(
    readonly name: string,
    readonly page: Page,
  ) {}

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
      mimeType: "application/pdf",
      buffer: readFileSync(path.join(FILES, name)),
    }));
    await this.page.getByLabel("Choose files").setInputFiles(files);
  }
}

export const test = base.extend<{ person: Person }>({
  person: async ({ page }, provide, info) => {
    const name = `person-${info.testId}-${info.repeatEachIndex}`;
    await page.addInitScript((name) => localStorage.setItem("person", name), name);
    await provide(new Person(name, page));
  },
});

export { expect } from "@playwright/test";
