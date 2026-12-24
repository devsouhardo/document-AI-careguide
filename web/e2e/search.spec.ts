import AxeBuilder from "@axe-core/playwright";

import { expect, Person, test } from "./person";

/** These tests have no key for the AI, so they also show the search without its part. */

test("find an invoice, open it at its page, and correct it", async ({ person, page, browser }) => {
  await person.read("sample.pdf");
  await page.getByRole("link", { name: "Files", exact: true }).last().click();
  const words = page.getByLabel(/^Words/);
  const results = page.getByRole("region", { name: "Results" });
  const find = async (text: string) => {
    await words.fill(text);
    await page.keyboard.press("Enter");
    await page.waitForURL((url) => url.searchParams.get("q") === text);
    await expect(results.getByRole("status")).toHaveText(/invoices?$/);
  };

  await person.step("search by words", async () => {
    await find("mixer tap");
    await expect(results.getByRole("link")).toHaveText(["Cedar Ridge Plumbing"]);
    await expect(results).toContainText("sample.pdf, page 4");
    await expect(results).toContainText("Description: Replace mixer tap");
    await expect(results).toContainText("These results match the words only");
  });

  await person.step("search with filters only, and reload", async () => {
    await words.fill("");
    await page.getByRole("button", { name: "Filters" }).click();
    await page.getByLabel("Total from").fill("600");
    await page.getByLabel("From date").fill("2026-03-15");
    await page.getByRole("button", { name: "Apply filters" }).click();
    await expect(results.getByRole("link")).toHaveText(["Bluepeak Lab Supplies"]);
    await page.reload();
    await expect(page.getByLabel("Total from")).toHaveValue("600");
    await expect(results.getByRole("link")).toHaveText(["Bluepeak Lab Supplies"]);
  });

  await person.step("back to the files", async () => {
    await page.getByRole("link", { name: "All files" }).click();
    await expect(results).toHaveCount(0);
    await expect(page.getByRole("list", { name: "Your files" })).toBeVisible();
    await expect(page.getByLabel(/^Words/)).toHaveValue("");
  });

  await person.step("open the value on its page", async () => {
    await page.goto("/");
    await find("cedar");
    await results.getByRole("link").click();
    await expect(page.getByRole("img", { name: /^Page 4 of the file/ })).toBeVisible();
    await expect(page.getByTestId("mark")).toBeInViewport();
    await expect(page.getByRole("button", { name: "Cedar Ridge Plumbing", exact: true })).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByRole("link", { name: "Check this invoice" })).toBeVisible();
    const address = page.url();
    await page.getByRole("link", { name: "Search results" }).click();
    await expect(page.getByLabel(/^Words/)).toHaveValue("cedar");
    await expect(results.getByRole("link")).toHaveText(["Cedar Ridge Plumbing"]);
    // The same address asks about the value.
    await page.goto(address.replace("/documents", "/review"));
    await expect(page.locator("[role=group]").getByRole("heading", { level: 2 })).toHaveText(/supplier/i);
  });

  await person.step("the old text is gone from the search", async () => {
    await page.keyboard.press("e");
    await page.getByLabel(/^The right /).fill("Maple Plumbing");
    await page.keyboard.press("Enter");
    await expect(page.locator("[role=group]").getByRole("heading", { level: 2 })).not.toHaveText(/supplier/i);
    await page.goto("/");
    await find("cedar");
    await expect(results.getByRole("status")).toHaveText("0 invoices");
    await find("maple");
    await expect(results.getByRole("link")).toHaveText(["Maple Plumbing"]);
  });

  const context = await browser.newContext();
  const stranger = new Person(`${person.name}-stranger`, await context.newPage());
  await stranger.signIn();
  await stranger.step("someone else finds nothing, also with an old address", async () => {
    await stranger.page.goto(new URL("/search?q=maple", page.url()).href);
    await expect(stranger.page.getByRole("status")).toHaveText("0 invoices");
  });
  await context.close();
});

for (const colorScheme of ["light", "dark"] as const) {
  test(`the search can be used by everyone, ${colorScheme}`, async ({ person, page }) => {
    await page.emulateMedia({ colorScheme });
    await person.read("sample.pdf");
    await person.step("results", async () => {
      await page.goto("/?currency=USD&amount_max=1000.00");
      await expect(page.getByRole("region", { name: "Results" }).getByRole("link")).toHaveCount(3);
    });
    const { violations } = await new AxeBuilder({ page }).analyze();
    expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)])).toEqual([]);
    const beyond = () => document.documentElement.scrollWidth - window.innerWidth;
    expect(await page.evaluate(beyond)).toBeLessThanOrEqual(0);
  });
}

test("the header fits every phone, also in a wide font", async ({ person, page }) => {
  await page.goto("/");
  const header = page.getByRole("banner");
  await expect(header.getByRole("link", { name: "Files", exact: true })).toBeVisible();
  // The second is about a fifth wider than Arial, and the last far wider than any font.
  for (const spacing of ["normal", "0.1em", "0.4em"]) {
    await page.addStyleTag({ content: `* { letter-spacing: ${spacing} }` });
    for (const width of [320, 360, 390, 412, 480, 576, 577]) {
      await page.setViewportSize({ width, height: 800 });
      const outside = await header.evaluate((element, oneRow) => {
        const { left, right } = element.getBoundingClientRect();
        const parts = [...element.querySelectorAll("a, nav, :scope > :last-child")];
        const boxes = parts.map((part) => part.getBoundingClientRect());
        const over = boxes.some((box) => box.left < left + 16 || box.right > right - 16 + 0.5);
        const links = [...element.querySelectorAll("nav a")].map((a) => a.getBoundingClientRect());
        const wrapped = oneRow && links.some((box) => box.top !== links[0]?.top);
        return over || wrapped || document.documentElement.scrollWidth > window.innerWidth;
        // In a font that is too wide for one row, they go on in a second one.
      }, spacing === "normal");
      expect(outside, `${width} pixels, letter spacing ${spacing}`).toBe(false);
    }
  }
  await person.step("the widest", async () => page.setViewportSize({ width: 320, height: 800 }));
});
