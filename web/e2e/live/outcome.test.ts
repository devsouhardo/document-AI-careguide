import { readFileSync } from "node:fs";

import { expect, test } from "vitest";

import { limitReached } from "./outcome";

const page = (detail: string | null) => ({
  page: 1,
  state: "failed" as const,
  outcome: "failed" as const,
  detail,
  attempts: 1,
});

test("a limit is no failure of the site", () => {
  const why = "Today's free AI readings are used up";
  expect(limitReached({ paused_until: "2026-12-25T08:00:00Z", paused_why: why })).toBe(why);
  expect(limitReached({ error: "You've reached today's limit of 100 files. Upload it tomorrow" })).toMatch(/files/);
  const scans = "This month's limit for reading scans is reached. Check this page yourself";
  expect(limitReached({ error: "No page could be read", pages: [page(scans)] })).toBe(scans);
});

test("anything else is, also a key that Google refuses", () => {
  expect(limitReached({ error: "No page could be read", pages: [page("The AI couldn't answer")] })).toBeNull();
  expect(limitReached({ error: null, pages: [page(null)] })).toBeNull();
  // Everyone waits a minute for this one, so it isn't the end of the day's requests.
  expect(limitReached({ paused_until: "2026-12-24T08:00:00Z", paused_why: "Many files are being read right now" })).toBeNull();
});

test("the API still says it in these words", () => {
  const api = (path: string) => readFileSync(`../api/app/${path}`, "utf8");
  expect(api("jobs/limits.py")).toContain('"Today\'s free AI readings are used up"');
  expect(api("jobs/limits.py")).toContain("You've reached today's limit of {most} pages");
  expect(api("jobs/limits.py")).toContain("You've reached today's limit of {most} files");
  expect(api("files/ocr.py")).toContain("This month's limit for reading scans is reached");
});
