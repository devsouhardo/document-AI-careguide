import { expect, isUsable, test } from "./person";

const DARK = "rgb(15, 15, 15)";
const LIGHT = "rgb(244, 244, 242)";

test("a theme is chosen by keyboard, and is there from the start of the next page", async ({
  person,
  page,
}) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/");
  const body = page.locator("body");
  await expect(body).toHaveCSS("background-color", LIGHT);

  await person.step("choose dark by keyboard", async () => {
    await page.getByRole("button", { name: "Theme: Same as device" }).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("menuitemradio", { name: "Same as device" })).toBeChecked();
    await page.keyboard.press("d");
    await page.keyboard.press("Enter");
    await expect(page.getByRole("button", { name: "Theme: Dark" })).toBeFocused();
    await expect(body).toHaveCSS("background-color", DARK);
    await isUsable(page);
  });

  // Without any other script, so nothing could put it right later.
  await page.route("**/_next/**/*.js", (route) => route.abort());
  await page.reload();
  await expect(body).toHaveCSS("background-color", DARK);
  await page.unroute("**/_next/**/*.js");

  // The other way round, a picture isn't dimmed either.
  await page.emulateMedia({ colorScheme: "dark" });
  await person.read("sample.pdf");
  const picture = page.getByRole("img", { name: /^Page 1 of the file/ });
  await expect(picture).toHaveCSS("filter", "brightness(0.9)");
  await page.getByRole("button", { name: "Theme: Dark" }).click();
  await page.getByRole("menuitemradio", { name: "Light" }).click();
  await expect(body).toHaveCSS("background-color", LIGHT);
  await expect(picture).toHaveCSS("filter", "none");
  await person.step("light on a dark device", () => isUsable(page));

  await page.getByRole("button", { name: "Theme: Light" }).click();
  await page.getByRole("menuitemradio", { name: "Same as device" }).click();
  await expect(body).toHaveCSS("background-color", DARK);
});

test("the head of the demo fits a small phone", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await page.goto("/");
  await expect(page.getByRole("button", { name: /^Theme/ })).toBeVisible();
  await isUsable(page);
  await page.getByRole("button", { name: "Open the demo" }).click();
  await expect(page.getByRole("button", { name: "Leave" })).toBeVisible();
  await isUsable(page);
});
