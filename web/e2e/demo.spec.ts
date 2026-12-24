import { expect, isUsable, left, question, test } from "./person";

test("a visitor gets from the start to a flagged value, and puts the demo back", async ({
  page,
  isMobile,
}) => {
  test.skip(isMobile, "Everyone shares the demo, and this would put it back in the middle");
  await page.goto("/");
  await page.getByRole("button", { name: "Open the demo" }).click();
  const demo = page.getByRole("complementary", { name: "Demo" });
  await expect(demo).toBeVisible();
  const list = page.getByRole("list", { name: "Your files" });
  const again = async () => {
    await demo.getByRole("button", { name: "Start the demo over" }).click();
    await expect(demo.getByRole("button", { name: "Start the demo over" })).toBeEnabled();
    await expect(list.getByRole("listitem")).toHaveCount(3);
  };
  await again();
  await isUsable(page);

  const finished = page.getByRole("button", { name: "Finished 2" });
  await finished.click();
  await expect(list.getByRole("link")).toHaveText(["supplier-invoices.pdf", "ledger.xlsx"]);
  await isUsable(page);
  await finished.click();
  await expect(list.getByRole("listitem")).toHaveCount(3);

  const start = page.getByRole("link", { name: /^Answer \d+ questions$/ });
  const questions = await start.textContent();
  await start.click();
  await expect(question(page)).toBeFocused();
  await expect(page.getByRole("img", { name: /^Page \d+ of the file$/ })).toBeVisible();
  const before = await left(page).textContent();
  await page.keyboard.press("a");
  await expect(left(page)).not.toHaveText(before ?? "");
  await page.goto("/");
  await expect(start).toBeVisible();
  await expect(start).not.toHaveText(questions ?? "");

  await again();
  await expect(start).toHaveText(questions ?? "");
  await page.getByRole("button", { name: "Leave" }).click();
  await expect(page.getByRole("button", { name: "Open the demo" })).toBeVisible();
});

for (const colorScheme of ["light", "dark"] as const) {
  test(`the first screen can be used by everyone, ${colorScheme}`, async ({ page }) => {
    await page.emulateMedia({ colorScheme });
    await page.goto("/");
    await expect(page.getByRole("button", { name: "Open the demo" })).toBeVisible();
    await isUsable(page);
  });
}

test("a sample can be uploaded with one press", async ({ person, page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "An invoice with orders for the AI" }).click();
  await page.getByRole("link", { name: "orders-for-the-ai.pdf" }).click();
  await page.waitForURL(/\/documents\?/);
  await person.step("it is read", () => expect(page.getByText(/^Done/)).toBeVisible());
});
