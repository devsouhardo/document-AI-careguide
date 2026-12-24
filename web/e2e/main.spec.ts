import type { Page } from "@playwright/test";

import { expect, isUsable, Person, test } from "./person";

/** The main paths, as a person would take them. Each step leaves a screenshot in the report. */

const progress = (page: Page) => page.getByRole("region", { name: "Pages" }).getByRole("listitem");
// Not among the uploads, where a file that has just arrived is still shown for a moment.
const row = (page: Page, name: string) =>
  page
    .getByRole("list", { name: "Your files" })
    .getByRole("listitem")
    .filter({ hasText: name });
const invoice = (page: Page, number: number) =>
  page.getByRole("region", { name: `Invoice ${number}`, exact: true });

/** Shows one page of the file, with what was read from it. */
const openPage = (page: Page, number: number) =>
  progress(page).getByRole("button", { name: new RegExp(`^Page ${number}\\b`) }).click();

/** Skips to the wrong total of the receipt and corrects it, with the keyboard alone. */
async function fixTheTotal(page: Page) {
  await page.getByRole("link", { name: /^Answer \d+ questions$/ }).focus();
  await page.keyboard.press("Enter");
  const question = page.locator("[role=group]");
  await expect(question).toBeFocused();
  const wrong = page.getByText("The lines add up to 24.00, not 26.00");
  while (!(await wrong.isVisible())) {
    const name = await question.getAttribute("aria-labelledby");
    await page.keyboard.press("s");
    await expect(question).not.toHaveAttribute("aria-labelledby", name ?? "");
    await expect(question).toBeFocused();
  }
  await page.keyboard.press("f");
  await page.keyboard.type("24.00");
  await page.keyboard.press("Enter");
  await expect(wrong).toHaveCount(0);
}

test("upload the 5-page file, watch its progress and see the results", async ({ person, page }) => {
  await person.orders({ hold: [4, 5] });
  await person.step("upload", async () => {
    await page.goto("/");
    await person.upload("sample.pdf");
    await expect(row(page, "sample.pdf")).toContainText("Reading");
  });

  const summary = page.getByText("Reading, 3 of 5 pages finished");
  await person.step("open it by keyboard while it is being read", async () => {
    await page.getByRole("link", { name: "sample.pdf" }).focus();
    await page.keyboard.press("Enter");
    await expect(summary).toBeVisible();
    await expect(progress(page).filter({ hasText: "Reading" })).toHaveCount(2);
    await expect(invoice(page, 1)).toBeVisible();
    await expect(page.getByText("Questions come when the whole file has been read")).toBeVisible();
    await expect(page.getByRole("link", { name: /^Answer/ })).toHaveCount(0);
  });

  await person.step("how far it is", async () => {
    await expect(page.getByRole("region", { name: "Progress" })).toContainText(/left|on its way/);
    await isUsable(page);
  });

  await person.step("reload in the middle", async () => {
    await page.reload();
    await expect(summary).toBeVisible();
    await expect(invoice(page, 1)).toBeVisible();
  });

  await person.step("finished", async () => {
    await person.orders({});
    await expect(page.getByText(/^Done, \d invoices on 5 pages$/)).toBeVisible();
    await expect(progress(page).filter({ hasText: "Reading" })).toHaveCount(0);
    await expect(invoice(page, 1)).toContainText("977.40");
    await openPage(page, 5);
    await expect(invoice(page, 4)).toContainText("The lines add up to 24.00, not 26.00");
  });

  await person.step("back in the list", async () => {
    await page.getByRole("link", { name: "Files", exact: true }).last().click();
    await expect(row(page, "sample.pdf")).toContainText(/Done, 5 pages\d+ questions/);
  });
});

test("fix the wrong total by keyboard, and find it saved after a reload", async ({
  person,
  page,
}) => {
  await person.read("sample.pdf");
  await person.step("fix the total", () => fixTheTotal(page));

  await person.step("reload", async () => {
    await page.reload();
    await page.getByText("All values").click();
    const total = page.getByRole("button", { name: /^Invoice 4, Total/ });
    await expect(total).toContainText("24.00");
    await expect(total).toContainText("Confirmed");
  });

  await person.step("the results have it too", async () => {
    await page.getByRole("link", { name: "Back to the file" }).first().click();
    await openPage(page, 5);
    await expect(invoice(page, 4)).toContainText("Total24.00");
    await expect(invoice(page, 4)).not.toContainText("26.00");
  });
});

test("a corrupted file doesn't stop the good one beside it", async ({ person, page }) => {
  await person.step("upload both", async () => {
    await page.goto("/");
    await person.upload("bad-corrupted.pdf", "sample.pdf");
    await expect(row(page, "sample.pdf")).toContainText("Done, 5 pages");
    await expect(row(page, "bad-corrupted.pdf")).toContainText("damaged");
  });

  await person.step("open the corrupted one", async () => {
    await page.getByRole("link", { name: "bad-corrupted.pdf" }).click();
    await expect(page.getByText(/damaged/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Try this file again" })).toBeVisible();
  });
});

test("retry a failed page without losing a correction", async ({ person, page }) => {
  await person.orders({ fail: [2] });
  await person.step("page 2 fails", async () => {
    await person.read("sample.pdf");
    await expect(page.getByText("Partly done. Page 2 could not be read")).toBeVisible();
  });

  await person.step("correct a value on page 5", async () => {
    await fixTheTotal(page);
    await page.getByRole("link", { name: "Back to the file" }).first().click();
  });

  const retry = page.getByRole("button", { name: "Retry page 2" });
  await person.step("it fails again and says how often", async () => {
    await retry.click();
    await openPage(page, 2);
    await expect(page.getByText("Page 2: The AI didn't answer (tried 2 times)")).toBeVisible();
  });

  await person.step("only page 2 is read again", async () => {
    await person.orders({ hold: [2] });
    await retry.click();
    await expect(progress(page).filter({ hasText: "Reading" })).toContainText("Page 2");
  });

  await person.step("finished, with the correction still there", async () => {
    await person.orders({});
    await expect(page.getByText(/^Done, \d invoices on 5 pages$/)).toBeVisible();
    await openPage(page, 5);
    await expect(retry).toHaveCount(0);
    await expect(invoice(page, 4)).toContainText("Total24.00");
  });
});

test("a second person can't open the first person's file", async ({ person, page, browser }) => {
  await person.read("sample.pdf");
  const address = page.url();

  const context = await browser.newContext();
  const stranger = new Person(`${person.name}-stranger`, await context.newPage());
  await stranger.signIn();
  await stranger.step("the list is empty", async () => {
    await stranger.page.goto(new URL("/", address).href);
    await expect(stranger.page.getByText("Nothing here yet.")).toBeVisible();
  });
  for (const place of ["documents", "review"]) {
    await stranger.step(`the address of ${place} leads nowhere`, async () => {
      await stranger.page.goto(address.replace("documents", place));
      await expect(stranger.page.getByRole("alert").getByText("There is no such file.")).toBeVisible();
      await expect(stranger.page.getByText("sample.pdf")).toHaveCount(0);
    });
  }
  await context.close();
});

test("delete a file by keyboard while it is being read", async ({ person, page }) => {
  await person.orders({ hold: [4, 5] });
  await page.goto("/");
  await expect(page.getByText(/deleted for good 7 days after you upload them/)).toBeVisible();
  await person.upload("sample.pdf");
  await expect(row(page, "sample.pdf")).toContainText("Kept until");
  await page.getByRole("link", { name: "sample.pdf" }).click();
  await expect(page.getByText("Reading, 3 of 5 pages finished")).toBeVisible();
  const address = page.url();

  const more = page.getByRole("button", { name: "More" });
  const ask = async () => {
    await more.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("menuitem", { name: /^Delete this file/ })).toBeFocused();
    await page.keyboard.press("Enter");
  };
  for (const colorScheme of ["light", "dark"] as const) {
    await person.step(`asks once more, ${colorScheme}`, async () => {
      await page.emulateMedia({ colorScheme });
      await ask();
      await expect(page.getByRole("button", { name: "Keep it" })).toBeFocused();
      await isUsable(page);
    });
    await page.keyboard.press("Escape");
    await expect(more).toBeFocused();
  }

  await person.step("it is gone from the list", async () => {
    await ask();
    await expect(page.getByRole("button", { name: "Keep it" })).toBeFocused();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    await expect(page.getByText("Nothing here yet.")).toBeVisible();
  });

  await person.step("and so is its page", async () => {
    await page.goto(address);
    await expect(page.getByRole("alert").getByText("There is no such file.")).toBeVisible();
  });
});
