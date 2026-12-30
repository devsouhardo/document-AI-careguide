import type { Page } from "@playwright/test";

import {
  type Answer,
  answers,
  clear,
  expect,
  isUsable,
  left,
  question,
  startReview,
  test,
} from "./person";

test("the 5-page file is cleared with the keyboard alone", async ({ person, page }) => {
  await person.read("sample.pdf");
  await startReview(page);

  // Skipping comes back at the end.
  const first = await question(page).getByRole("heading", { level: 2 }).textContent();
  await page.keyboard.press("s");
  await expect(question(page)).toBeFocused();
  // Escape leaves the value as it was.
  await page.keyboard.press("e");
  await expect(page.getByLabel(/^The right /)).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(question(page)).toBeFocused();

  for (;;) {
    const before = await left(page).textContent();
    await page.keyboard.press("y");
    await expect(page.getByRole("status")).not.toHaveText(before ?? "");
    if (await page.getByRole("heading", { name: /You skipped/ }).isVisible()) break;
    await expect(question(page)).toBeFocused();
  }
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(question(page).getByRole("heading", { level: 2 })).toHaveText(first ?? "");
  await clear(page);

  await page.reload();
  await expect(page.getByText("Nothing left to check")).toBeVisible();
});

test("a review that is opened too early waits, and begins by itself", async ({ person, page }) => {
  await person.orders({ hold: [3] });
  await page.goto("/");
  await person.upload("sample.pdf");
  await page.getByRole("link", { name: "sample.pdf" }).click();
  await expect(page.getByText("Reading, 4 of 5 pages finished")).toBeVisible();
  await page.goto(page.url().replace("/documents", "/review"));
  await person.step("nothing is asked yet", async () => {
    const waits = page.getByRole("heading", { name: "Questions come when the whole file has been" });
    await expect(waits).toBeFocused();
    await expect(page.getByRole("status")).toHaveText("The file is still being read");
    await expect(question(page)).toHaveCount(0);
    await isUsable(page);
  });
  await page.emulateMedia({ colorScheme: "dark" });
  await person.step("in dark", async () => {});

  await person.orders({});
  await person.step("it begins by itself", async () => {
    await expect(question(page)).toBeFocused();
    await expect(left(page)).toHaveText(/^\d+ questions left$/);
  });
});

test("lines without headings are one question, and one value of it can be fixed", async ({
  person,
  page,
}) => {
  await person.read("sample.pdf");
  await startReview(page);
  const joint = page.getByRole("heading", { name: "Are these lines right?" });
  for (;;) {
    if (await joint.isVisible()) break;
    const before = await question(page).getAttribute("aria-labelledby");
    await page.keyboard.press("s");
    await expect(question(page)).not.toHaveAttribute("aria-labelledby", before ?? "");
    await expect(question(page)).toBeFocused();
  }
  await person.step("the joint question", async () => {
    // The amounts don't make the receipt's total, so they are asked about on their own.
    await expect(question(page)).toContainText("6 values in 2 lines");
    await expect(page.getByTestId("mark")).toBeInViewport();
  });
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    await isUsable(page);
    await person.step(`in ${colorScheme}`, async () => {});
  }

  const total = await left(page).textContent();
  await page.getByRole("button", { name: "Line 1, Quantity: 3" }).focus();
  await page.keyboard.press("Enter");
  // Pressing it says that it is wrong, so only the right one is asked for.
  await expect(question(page).getByRole("heading", { level: 2 })).toHaveText("What is the quantity?");
  await expect(page.getByLabel("The right quantity")).toBeFocused();
  await page.keyboard.type("8");
  await page.keyboard.press("Enter");
  await expect(joint).toBeVisible();
  await expect(question(page)).toBeFocused();
  await expect(question(page)).toContainText("5 values in 2 lines");
  await expect(left(page)).toHaveText(total ?? "");

  await page.keyboard.press("y");
  await expect(left(page)).not.toHaveText(total ?? "");
  await page.reload();
  await page.getByText("All values").click();
  const fixed = page.getByRole("button", { name: /Invoice 4, Line 1, Quantity/ });
  await expect(fixed).toContainText("8");
  await expect(fixed).toContainText("Confirmed");
});

/** Where the mark is on the picture, in fractions of it. */
async function marked(page: Page) {
  const mark = page.getByTestId("mark");
  await expect(mark).toBeInViewport();
  const picture = page.getByRole("img", { name: /^Page \d+ of the file/ });
  await expect.poll(() => picture.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeTruthy();
  const [inner, outer] = [await mark.boundingBox(), await picture.boundingBox()];
  if (!inner || !outer) throw new Error("There is no mark or no picture");
  return {
    left: (inner.x - outer.x) / outer.width,
    top: (inner.y - outer.y) / outer.height,
    right: (inner.x + inner.width - outer.x) / outer.width,
    bottom: (inner.y + inner.height - outer.y) / outer.height,
  };
}

const NAMES = { invoice_number: "Number", supplier: "Supplier", tax: "Tax", total: "Total" };

for (const [kind, file, invoice] of [
  ["digital", "sample.pdf", 0],
  ["scanned", "sample.pdf", 2],
  ["sideways", "trap-sideways.pdf", 0],
] as const) {
  test(`the mark is on the right words of a ${kind} page`, async ({ person, page }) => {
    await person.read(file);
    await page.goto(page.url().replace("/documents", "/review"));
    await page.getByText("All values").click();

    for (const [field, name] of Object.entries(NAMES)) {
      const known = answers(file).invoices[invoice]?.[field] as Answer;
      const start = file === "sample.pdf" ? `Invoice ${invoice + 1}, ${name}` : name;
      await page.getByRole("button", { name: new RegExp(`^${start} `) }).click();
      await expect(question(page).getByRole("heading", { level: 2 })).toHaveText(new RegExp(name, "i"));
      const found = await marked(page);
      const box = known.place?.box;
      if (!box) throw new Error("The answers have no place for this");
      // The drawing knows where it put the words. The scan was straightened by a degree or two,
      // so its words moved a little.
      const near = kind === "scanned" ? 0.02 : 0.006;
      for (const side of ["left", "top", "right", "bottom"] as const) {
        expect(Math.abs(found[side] - box[side]), `${name}, ${side}`).toBeLessThan(near);
      }
    }
  });
}

test("a value without a spot shows the whole page and says so", async ({ person, page }) => {
  await person.read("sample.pdf");
  await page.goto(page.url().replace("/documents", "/review"));
  await page.getByText("All values").click();
  await page.getByRole("button", { name: /Invoice 4, Customer/ }).click();
  await expect(page.getByText("Page 5. There is no exact spot for this")).toBeVisible();
  await expect(page.getByTestId("mark")).toHaveCount(0);
});

test("a spreadsheet shows the cell instead of a page", async ({ person, page }) => {
  await person.read("sample.xlsx");
  await page.goto(page.url().replace("/documents", "/review"));
  await page.getByText("All values").click();
  await page.getByRole("button", { name: /Invoice 3, Total/ }).click();
  await expect(page.getByText("Sheet “Invoices”, cell H4")).toBeVisible();
  const row = page.getByRole("region", { name: "Row 4" });
  await expect(row.locator("[data-marked=true]")).toHaveText("327.60");
});

for (const colorScheme of ["light", "dark"] as const) {
  test(`every page can be used by everyone, ${colorScheme}`, async ({ person, page }) => {
    await page.emulateMedia({ colorScheme });
    await person.orders({ fail: [2] });
    await person.read("sample.pdf");
    await expect(page.getByRole("region", { name: "Invoice 1", exact: true })).toBeVisible();
    await isUsable(page);
    await startReview(page);
    await expect(page.getByRole("img", { name: /^Page/ })).toBeVisible();
    await page.getByText("All values").click();
    await isUsable(page);
    await page.goto("/");
    await expect(page.getByRole("link", { name: "sample.pdf" })).toBeVisible();
    await isUsable(page);
  });
}

test("nothing moves when the picture of the page arrives", async ({ person, page }) => {
  await person.read("sample.pdf");
  let arrive = () => {};
  const arrived = new Promise<void>((resolve) => (arrive = resolve));
  await page.route("**/pages/*/image", async (route) => {
    await arrived;
    await route.continue();
  });
  await page.goto(page.url().replace("/documents", "/review"));
  const all = page.getByText("All values");
  const picture = page.getByRole("img", { name: /^Page \d+ of the file/ });
  const top = async () => Math.round((await all.boundingBox())?.y ?? 0);

  await expect(page.getByText("Loading the page…")).toBeVisible();
  const before = await top();
  arrive();
  await expect(picture).toBeVisible();
  expect(await top()).toBe(before);

  // The same for a whole page, which is as high as it needs to be.
  await page.unroute("**/pages/*/image");
  let next = () => {};
  const second = new Promise<void>((resolve) => (next = resolve));
  await page.route("**/pages/*/image", async (route) => {
    await second;
    await route.continue();
  });
  await all.click();
  await page.getByRole("button", { name: /Invoice 4, Customer/ }).click();
  await expect(page.getByText(/There is no exact spot for this/)).toBeVisible();
  await expect(page.getByText("Loading the page…")).toBeVisible();
  const whole = await top();
  next();
  await expect(picture).toBeVisible();
  expect(await top()).toBe(whole);
});

test("the same supplier is asked about once, and says which invoices the answer covers", async ({
  person,
  page,
}) => {
  await person.read("mixed-15.pdf");
  await startReview(page);
  // These suppliers are only sure because the page names another customer.
  await page.getByText("All values").click();
  for (const number of [1, 2, 7, 9]) {
    const customer = page.getByRole("button", { name: new RegExp(`^Invoice ${number}, Customer`) });
    await customer.click();
    await page.keyboard.press("e");
    await expect(page.getByLabel("The right customer")).toBeFocused();
    await page.keyboard.type("Example Clinic North");
    await page.keyboard.press("Enter");
    await expect(customer).toContainText("Example Clinic North");
  }
  await page.reload();
  const covers = page.getByRole("list", { name: "Your answer covers" }).getByRole("button");
  await person.step("before the answer", async () => {
    await expect(question(page).getByRole("heading", { level: 2 })).toHaveText("Is this the right supplier for all 4 invoices?");
    await expect(question(page)).toContainText("Invoices 1, 2, 7 and 9");
    await expect(covers).toHaveCount(4);
    await expect(page.getByTestId("mark")).toBeInViewport();
    await isUsable(page);
  });
  await page.emulateMedia({ colorScheme: "dark" });
  await isUsable(page);
  await person.step("in dark", async () => {});

  // One of them can be looked at and fixed alone, and taking that back leads to the question.
  await covers.nth(2).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText("Page 9", { exact: true })).toBeVisible();
  await expect(page.getByTestId("mark")).toBeInViewport();
  await page.keyboard.press("e");
  await expect(question(page)).toContainText("Invoices 1, 2 and 9 have the same name");
  await expect(page.getByText("Page 9", { exact: true })).toBeVisible();
  await person.step("one of them alone", async () => {});
  await expect(page.getByLabel("The right supplier")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(question(page)).toContainText("Invoices 1, 2, 7 and 9");
  await expect(question(page)).toBeFocused();

  const before = Number((await left(page).textContent())?.match(/\d+/)?.[0]);
  await page.keyboard.press("y");
  await person.step("after the answer", async () => {
    await expect(page.getByText("Invoices 1, 2, 7 and 9: “Alder Stationery Ltd” is settled")).toBeVisible();
    await expect(left(page)).toHaveText(`${before - 1} questions left`);
  });

  await page.reload();
  await page.getByText("All values").click();
  const row = (number: number) => page.getByRole("button", { name: new RegExp(`^Invoice ${number}, Supplier`) });
  await expect(row(1)).toContainText("Confirmed");
  for (const number of [2, 7, 9]) {
    await expect(row(number)).toContainText("Settled by your answer about invoice 1");
  }
  await person.step("all values", async () => {
    await row(2).scrollIntoViewIfNeeded();
    await isUsable(page);
  });

  // Another answer about the first asks about the others again.
  await row(1).click();
  await expect(question(page)).toContainText("Your answer also settled invoices 2, 7 and 9");
  await page.keyboard.press("e");
  await expect(page.getByLabel(/^The right /)).toBeFocused();
  await page.keyboard.type("Alder Paper");
  await page.keyboard.press("Enter");
  await expect(left(page)).toHaveText(`${before} questions left`);
  await expect(row(1)).toContainText("Alder Paper");
  await expect(row(2)).toContainText("To check");
});
