import { expect, isUsable, left, question, test } from "./person";

test("a visitor gets from the start to a flagged value, and puts the demo back", async ({
  page,
  isMobile,
}) => {
  test.skip(isMobile, "Everyone shares the demo, and this would put it back in the middle");
  await page.goto("/");
  await page.getByRole("button", { name: "Open the demo" }).click();
  const demo = page.getByRole("button", { name: "Shared demo" });
  const list = page.getByRole("list", { name: "Your files" });
  const again = async () => {
    await demo.click();
    await isUsable(page);
    await page.getByRole("button", { name: "Start the demo over" }).click();
    // The page is loaded again.
    await expect(page.getByRole("dialog", { name: "Demo" })).toHaveCount(0);
    await expect(list.getByRole("listitem")).toHaveCount(3);
  };
  await again();
  await isUsable(page);

  // The one that waits for a person is the first.
  await expect(list.getByRole("listitem").first()).toContainText("mixed-15-pages.pdf");
  await expect(list.getByText("Checked")).toHaveCount(2);

  const start = page.getByRole("link", { name: /^Answer \d+ questions$/ });
  const questions = await start.textContent();
  await start.click();
  await expect(question(page)).toBeFocused();
  await expect(page.getByRole("img", { name: /^Page \d+ of the file$/ })).toBeVisible();
  const before = await left(page).textContent();
  await page.keyboard.press("y");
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
  await page.getByRole("button", { name: "An invoice that tries to trick the AI" }).click();
  await page.getByRole("link", { name: "orders-for-the-ai.pdf" }).click();
  await page.waitForURL(/\/documents\?/);
  await person.step("it is read", () => expect(page.getByText(/^Done/)).toBeVisible());
});

test("the sample with mistakes is asked about, and the correct one isn't", async ({ person, page }) => {
  await page.goto("/");
  const files = page.getByRole("list", { name: "Your files" });
  const file = (name: string) => files.getByRole("listitem").filter({ hasText: name });
  await page.getByRole("button", { name: "Correct invoices" }).click();
  await expect(file("correct-invoices.pdf")).toContainText("Checked");
  await person.openUpload();
  await person.step("the upload", () => isUsable(page));
  await page.getByRole("button", { name: "Invoices with mistakes" }).click();
  await expect(file("invoices-with-mistakes.pdf")).toContainText(/\d questions/);
  await person.step("both samples", () => isUsable(page));

  await page.getByRole("link", { name: "Compare", exact: true }).click();
  await page.getByLabel("Left file").selectOption("correct-invoices.pdf");
  await page.getByLabel("Right file").selectOption("invoices-with-mistakes.pdf");
  await expect(page.getByRole("link", { name: /questions in invoices-with-mistakes.pdf$/ })).toBeVisible();
  await page.getByRole("button", { name: "Compare", exact: true }).click();
  await expect(page.getByText("3 invoices compared")).toBeVisible();
  await person.step("what differs", async () => {
    const row = page
      .getByRole("article", { name: "HO-3317" })
      .getByRole("row")
      .filter({ has: page.getByRole("rowheader", { name: "Total" }) });
    await expect(row).toContainText("319.68");
    await expect(row).toContainText("391.68");
    await isUsable(page);
  });
});
