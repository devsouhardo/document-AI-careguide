import { writeFileSync } from "node:fs";

import { expect, test } from "@playwright/test";

import { left, question } from "../person";

const { DOCUMENT = "", PERSON = "", OUT = "" } = process.env;
const ANSWERS = 10;

test("the review of a very large file is usable", async ({ page }) => {
  await page.addInitScript((name) => localStorage.setItem("person", name), PERSON);
  const seconds = async (body: () => Promise<void>) => {
    const began = performance.now();
    await body();
    return Math.round((performance.now() - began) / 10) / 100;
  };

  const file = await seconds(async () => {
    await page.goto(`/documents?id=${DOCUMENT}`);
    await expect(page.getByText(/^(Done|Partly done)/)).toBeVisible();
  });
  const picture = page.getByRole("img", { name: /^Page \d+ of the file$/ });
  const first = await seconds(async () => {
    await page.goto(`/review?id=${DOCUMENT}`);
    await expect(question(page)).toBeFocused();
    await expect(picture).toBeVisible();
  });
  const questions = await left(page).textContent();
  const next: number[] = [];
  for (let answer = 0; answer < ANSWERS; answer++) {
    const before = await left(page).textContent();
    // The last answer ends the review.
    if (before?.startsWith("1 ")) break;
    next.push(
      await seconds(async () => {
        await page.keyboard.press("a");
        await expect(left(page)).not.toHaveText(before ?? "");
        await expect(question(page)).toBeFocused();
      }),
    );
  }
  next.sort((one, other) => one - other);
  writeFileSync(
    OUT,
    JSON.stringify({
      questions,
      file_opens_seconds: file,
      first_question_seconds: first,
      next_question_seconds: { usual: next[Math.floor(next.length / 2)], slowest: next.at(-1) },
    }),
  );
});
