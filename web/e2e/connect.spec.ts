import { expect, isUsable, test } from "./person";

/** `tests/test_mcp.py` asks through a real client. Here the key comes from the page. */

test("connect an agent, see what it asked, and cut it off", async ({ person, page, context }) => {
  await person.read("sample.pdf");
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  // Inside a file, a phone has only the way back.
  await page.getByRole("link", { name: "Files", exact: true }).first().click();
  await page.getByRole("link", { name: "Agents" }).click();
  const setup = page.getByRole("region", { name: "Finish connecting “Laptop”" });
  let command = "";

  await person.step("make a key by keyboard", async () => {
    await expect(page.getByText("None yet.")).toBeVisible();
    await page.getByLabel("Name of the key").focus();
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type("Laptop");
    await page.keyboard.press("Enter");
    await expect(setup.getByRole("heading", { name: "Finish connecting “Laptop”" })).toBeFocused();
    await expect(setup.getByText("Copied", { exact: true })).toBeVisible();
    command = await page.evaluate(() => navigator.clipboard.readText());
  });

  // Everything the agent uses is taken from the command that was copied.
  const [, address, key] = command.match(/ (http\S+) --header "Authorization: (Bearer \S+)"$/) ?? [];
  const ask = () =>
    page.request.post(address ?? "", {
      headers: { Authorization: key ?? "", Accept: "application/json, text/event-stream" },
      data: {
        jsonrpc: "2.0",
        id: 1,
        method: "tools/call",
        params: { name: "search_invoices", arguments: { q: "mixer tap" } },
      },
    });

  await person.step("the call is in the list", async () => {
    const answer = await ask();
    expect(answer.status()).toBe(200);
    expect(await answer.text()).toContain("Cedar Ridge Plumbing");
    await expect(setup.getByRole("heading", { name: "Connected" })).toBeVisible();
    await expect(page.getByRole("row", { name: /Laptop search invoices Answered$/ })).toBeVisible();
    await expect(page.getByText(/Read only\. Last used/)).toBeVisible();
    await setup.getByRole("button", { name: "Done" }).click();
    await expect(page.getByText(/cgk_/)).toHaveCount(0);
  });

  await person.step("cancel the key by keyboard", async () => {
    await page.getByRole("button", { name: "Cancel key “Laptop”" }).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("status").filter({ hasText: "no longer works" })).toBeVisible();
    expect((await ask()).status()).toBe(401);
  });
});

for (const colorScheme of ["light", "dark"] as const) {
  test(`connecting can be used by everyone, ${colorScheme}`, async ({ person, page }) => {
    await page.emulateMedia({ colorScheme });
    await page.goto("/connect");
    await person.step("the agents", () => isUsable(page));
    // As long as a name can be, and with nowhere to break it.
    const name = "W".repeat(60);
    await page.getByLabel("Name of the key").fill(name);
    await page.getByRole("radio", { name: "Another agent" }).check({ force: true });
    await page.getByRole("button", { name: "Make a key" }).click();
    await expect(page.getByText(/^cgk_/)).toBeVisible();
    await person.step("a new key", () => isUsable(page));
    await page.screenshot({ path: test.info().outputPath("whole.png"), fullPage: true });
    await page.getByRole("button", { name: `Cancel key “${name}”` }).click();
    await expect(page.getByRole("status").filter({ hasText: "no longer works" })).toBeVisible();
    await person.step("a cancelled key", () => isUsable(page));
  });
}

test("the focus stays where it was when no more keys can be made", async ({ person, page }) => {
  await page.goto("/connect");
  const button = page.getByRole("button", { name: "Connect Claude Code" });
  const listed = page.getByRole("button", { name: /^Cancel key/ });
  for (let made = 1; made <= 10; made++) {
    await page.getByLabel("Name of the key").fill(`Key ${made}`);
    await button.click();
    await expect(listed).toHaveCount(made);
    await page.getByRole("button", { name: "Hide the key and connect another" }).click();
  }
  await person.step("the 11th key", async () => {
    await page.getByLabel("Name of the key").fill("One more");
    await button.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("alert").filter({ hasText: "10 keys" })).toBeVisible();
    await expect(button).toBeFocused();
  });
});
