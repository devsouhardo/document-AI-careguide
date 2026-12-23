import { expect, test } from "./person";

test("a file goes from upload to finished, with a reload in the middle", async ({
  person,
  page,
}) => {
  await person.orders({ hold: [4, 5] });
  await page.goto("/");
  await person.upload("sample.pdf");
  // Reached and opened by keyboard.
  const link = page.getByRole("link", { name: "sample.pdf" });
  await link.focus();
  await page.keyboard.press("Enter");

  const progress = page.getByRole("region", { name: "Progress" }).getByRole("listitem");
  const summary = page.getByText("Reading, 3 of 5 pages finished");
  await expect(summary).toBeVisible();
  await expect(progress.filter({ hasText: "Finished" })).toHaveCount(3);
  await expect(page.getByRole("region", { name: "Invoice 1" })).toBeVisible();

  await page.reload();
  await expect(summary).toBeVisible();
  await expect(page.getByRole("region", { name: "Invoice 1" })).toBeVisible();

  await person.orders({});
  await expect(progress.filter({ hasText: "Finished" })).toHaveCount(5);
  await expect(page.getByText("Done, 5 pages")).toBeVisible();

  await page.getByRole("link", { name: "All files" }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "sample.pdf" })).toContainText(
    /Done, 5 pages\d+ values? to check/,
  );
});

test("nothing is wider than the screen", async ({ person, page }) => {
  await page.goto("/");
  await person.upload("sample.pdf");
  await page.getByRole("link", { name: "sample.pdf" }).click();
  await expect(page.getByText("Done, 5 pages")).toBeVisible();
  const beyond = () =>
    page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  await expect.poll(beyond).toBeLessThanOrEqual(0);
});

test("a failed page is read again, and the others are left alone", async ({ person, page }) => {
  await person.orders({ fail: [2] });
  await page.goto("/");
  await person.upload("sample.pdf");
  await page.getByRole("link", { name: "sample.pdf" }).click();
  await expect(page.getByText("Partly done. Page 2 could not be read")).toBeVisible();

  const retry = page.getByRole("button", { name: "Retry page 2" });
  await retry.click();
  await expect(page.getByText("Page 2: The AI didn't answer (tried 2 times)")).toBeVisible();

  await person.orders({ hold: [2] });
  await retry.click();
  const progress = page.getByRole("region", { name: "Progress" }).getByRole("listitem");
  await expect(progress.filter({ hasText: "Finished" })).toHaveCount(4);
  await person.orders({});
  await expect(page.getByText("Done, 5 pages")).toBeVisible();
  await expect(retry).toHaveCount(0);
});
