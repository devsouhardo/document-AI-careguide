import type { Locator, Page } from "@playwright/test";

import { clear, expect, isUsable, type Person, test } from "./person";

/** The PDF and the spreadsheet hold the same invoices, except for one total. */

const planted = (page: Page) => page.getByRole("article", { name: "CR-0077" });
const total = (page: Page) =>
  planted(page).getByRole("row").filter({ has: page.getByRole("rowheader", { name: "Total" }) });
const compared = (page: Page) => page.getByText("3 invoices compared");

async function readBoth(person: Person) {
  await person.read("sample.xlsx");
  await person.read("sample.pdf");
}

async function compareBoth(page: Page) {
  await page.getByRole("link", { name: "Compare with another file" }).click();
  await page.getByLabel("Right file").selectOption("sample.xlsx");
  await page.getByRole("button", { name: "Compare", exact: true }).click();
  await expect(compared(page)).toBeVisible();
}

/** Presses Tab as often as it takes, as somebody without a mouse does. */
async function tabTo(page: Page, target: Locator) {
  const has = () => target.evaluate((element) => element === document.activeElement);
  for (let times = 0; times < 60; times++) {
    if (await has()) return;
    await page.keyboard.press("Tab");
  }
  throw new Error("Tab doesn't lead there");
}

test("find the planted difference and open both sources", async ({ person, page }) => {
  // It reads two files, and answers every question about them.
  test.slow();
  await readBoth(person);
  await person.step("compare the two files", async () => {
    await compareBoth(page);
    await expect(page).toHaveURL(/\/compare\?id=/);
    await expect(page.getByText(/Everything matches/)).toHaveCount(0);
  });

  await person.step("the difference comes first among the unsure ones", async () => {
    await page.reload();
    await expect(page.getByRole("heading", { name: /^Unsure \(4\)/ })).toBeVisible();
    await expect(page.getByRole("article").first()).toHaveAccessibleName("CR-0077");
    await expect(total(page)).toContainText("372.60");
    await expect(total(page)).toContainText("327.60");
    await total(page).scrollIntoViewIfNeeded();
  });

  const left = page.getByRole("region", { name: "Left: sample.pdf" });
  const right = page.getByRole("region", { name: "Right: sample.xlsx" });
  await person.step("open both sources", async () => {
    await total(page).getByRole("button", { name: "372.60" }).click();
    await total(page).getByRole("button", { name: "327.60" }).click();
    await expect(left.getByText("Page 4")).toBeVisible();
    const picture = left.getByRole("img", { name: "Page 4 of the file" });
    await expect
      .poll(() => picture.evaluate((img: HTMLImageElement) => img.naturalWidth))
      .toBeTruthy();
    await expect(right.getByText("Sheet “Invoices”, cell H4")).toBeVisible();
    await expect(right.locator("[data-marked=true]")).toHaveText("327.60");
    await left.getByTestId("mark").scrollIntoViewIfNeeded();
    await expect(left.getByTestId("mark")).toBeInViewport();
    await isUsable(page);
  });
  await person.step("the marked cell", async () => {
    // Only the page is scrolled here. The row must have gone to the cell by itself.
    await right.getByRole("region", { name: "Row 4" }).scrollIntoViewIfNeeded();
    await expect(right.locator("[data-marked=true]")).toBeInViewport({ ratio: 0.9 });
  });

  await person.step("confirm the values of both files", async () => {
    const address = page.url();
    for (const name of ["sample.pdf", "sample.xlsx"]) {
      await page.goto(address);
      await page.getByRole("link", { name: `Check ${name}` }).click();
      await page.waitForURL(/\/review\?/);
      await clear(page);
    }
    await page.goto(address);
    await expect(page.getByText(/was read again or corrected since/)).toBeVisible();
    // Positions may have moved, so there is nothing to decide on an old answer.
    await expect(page.getByRole("button", { name: "Yes, the same" })).toHaveCount(0);
  });

  await person.step("compare again, and it is certain", async () => {
    await page.getByRole("button", { name: "Compare again" }).click();
    await expect(page.getByRole("heading", { name: "Different (1)" })).toBeVisible();
    await expect(compared(page)).toBeVisible();
    await expect(planted(page)).toHaveAttribute("data-found", "different");
    await expect(total(page)).toContainText("372.60");
    await expect(total(page)).toContainText("327.60");
    await expect(page.getByRole("heading", { name: "In one file only (1)" })).toBeVisible();
    await expect(page.getByRole("heading", { name: /^Unsure/ })).toHaveCount(0);
    // Matches are there, but folded away.
    await expect(page.getByRole("heading", { name: "The same (2)" })).toBeVisible();
    await expect(page.getByRole("article")).toHaveCount(2);
  });
});

test("compare, open both sources and decide with the keyboard alone", async ({ person, page }) => {
  await readBoth(person);
  const { keyboard } = page;
  await person.step("choose two files", async () => {
    // Inside a file, a phone has only the way back.
    await tabTo(page, page.getByRole("link", { name: "Files", exact: true }).first());
    await keyboard.press("Enter");
    await expect(page.getByRole("list", { name: "Your files" })).toBeVisible();
    await tabTo(page, page.getByRole("link", { name: "Compare", exact: true }));
    await keyboard.press("Enter");
    await tabTo(page, page.getByLabel("Left file"));
    await keyboard.type("sample.p");
    await tabTo(page, page.getByLabel("Right file"));
    await keyboard.type("sample.x");
    await tabTo(page, page.getByRole("button", { name: "Compare", exact: true }));
    await keyboard.press("Enter");
    await expect(compared(page)).toBeVisible();
  });

  await person.step("open and close the sources", async () => {
    for (const [value, side] of [
      ["372.60", "Left: sample.pdf"],
      ["327.60", "Right: sample.xlsx"],
    ] as const) {
      const button = total(page).getByRole("button", { name: value });
      await tabTo(page, button);
      await keyboard.press("Enter");
      await expect(page.getByRole("region", { name: side })).toBeVisible();
      await expect(button).toBeFocused();
      await keyboard.press("Enter");
      await expect(page.getByRole("region", { name: side })).toHaveCount(0);
    }
  });

  await person.step("say that it is the same invoice", async () => {
    await tabTo(page, planted(page).getByRole("button", { name: "Yes, the same" }));
    await keyboard.press("Enter");
    await expect(planted(page).getByText("You said this is the same invoice")).toBeVisible();
    await expect(planted(page).getByRole("heading")).toBeFocused();
    // The pairing is settled. Its values aren't.
    await expect(planted(page)).toHaveAttribute("data-found", "unsure");
    await expect(total(page)).toContainText("Not confirmed");
  });

  await person.step("take it back, and say that it isn't", async () => {
    await keyboard.press("Tab");
    await tabTo(page, planted(page).getByRole("button", { name: /^Undo/ }));
    await keyboard.press("Enter");
    await tabTo(page, planted(page).getByRole("button", { name: "No, two invoices" }));
    await keyboard.press("Enter");
    await expect(planted(page)).toHaveCount(2);
    await expect(page.getByText("2 invoices compared")).toBeVisible();
    // The one from the left file, which is where the pair was named after.
    await expect(page.locator("[data-left='3']")).toBeFocused();
    await page.reload();
    await expect(planted(page)).toHaveCount(2);
  });
});

for (const colorScheme of ["light", "dark"] as const) {
  test(`comparing can be used by everyone, ${colorScheme}`, async ({ person, page }) => {
    await page.emulateMedia({ colorScheme });
    await person.step("nothing to compare yet", async () => {
      await page.goto("/compare");
      await expect(page.getByText("You need two files that have been read")).toBeVisible();
      await isUsable(page);
    });
    await readBoth(person);
    await person.step("choose", async () => {
      await page.getByRole("link", { name: "Compare with another file" }).click();
      await expect(page.getByLabel("Left file")).toHaveValue(/./);
      await isUsable(page);
    });
    await person.step("the top of the answer", async () => {
      await page.getByLabel("Right file").selectOption("sample.xlsx");
      await page.getByRole("button", { name: "Compare", exact: true }).click();
      await expect(compared(page)).toBeVisible();
      await isUsable(page);
    });
    await person.step("everything unfolded", async () => {
      await page.locator("details").evaluateAll((all) => {
        for (const one of all) (one as HTMLDetailsElement).open = true;
      });
      await isUsable(page);
      await page.getByRole("heading", { name: /^Nothing looks different/ }).scrollIntoViewIfNeeded();
    });
  });
}

test("a file that is read again is checked from its comparison once it is ready", async ({
  person,
  page,
}) => {
  test.slow();
  await readBoth(person);
  await compareBoth(page);
  const address = page.url();
  await page.getByRole("link", { name: "sample.pdf", exact: true }).click();
  await person.orders({ hold: [3] });
  await page.getByRole("button", { name: "More" }).click();
  await page.getByRole("menuitem", { name: /^Read the file again/ }).click();
  await page.getByRole("button", { name: "Read all 5 pages again" }).click();
  await expect(page.getByText(/^Reading/)).toBeVisible();
  await expect(page.getByRole("link", { name: "Compare with another file" })).toHaveCount(0);

  await person.step("the comparison says so", async () => {
    await page.goto(address);
    await expect(page.getByText(/The left file is being read again/)).toBeVisible();
    await page.getByRole("button", { name: "Compare again" }).click();
    await expect(page.getByText("sample.pdf is still being read")).toBeVisible();
  });
  await person.step("its review waits, and begins by itself", async () => {
    await page.getByRole("link", { name: "Check sample.pdf" }).click();
    await expect(page.getByRole("heading", { name: /^Questions come when/ })).toBeVisible();
    await person.orders({});
    await expect(page.locator("[role=group]")).toBeFocused();
  });
});
