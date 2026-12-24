import { afterEach, expect, test, vi } from "vitest";

import { BEFORE_PAINT, chooseTheme, currentTheme, onTheme, PAPER } from "./theme";

const root = document.documentElement;
const bar = () => document.head.querySelector<HTMLMetaElement>("meta[name=theme-color]")?.content;

afterEach(() => {
  vi.restoreAllMocks();
  chooseTheme("system");
});

test("a choice is kept, and following the device again forgets it", () => {
  const heard = vi.fn();
  const stop = onTheme(heard);
  expect([currentTheme(), root.dataset.theme]).toEqual(["system", undefined]);

  chooseTheme("dark");
  expect([currentTheme(), root.dataset.theme, bar()]).toEqual(["dark", "dark", PAPER.dark]);
  chooseTheme("light");
  expect([currentTheme(), root.dataset.theme, bar()]).toEqual(["light", "light", PAPER.light]);
  chooseTheme("system");
  expect([currentTheme(), root.dataset.theme, bar()]).toEqual(["system", undefined, undefined]);
  expect(localStorage.getItem("theme")).toBeNull();
  expect(heard).toHaveBeenCalledTimes(3);
  stop();
});

test("the choice is on the page before anything else runs, and nothing else can be put there", () => {
  localStorage.setItem("theme", "dark");
  new Function(BEFORE_PAINT)();
  expect(root.dataset.theme).toBe("dark");
  localStorage.setItem("theme", "<b>");
  new Function(BEFORE_PAINT)();
  expect(root.dataset.theme).toBeUndefined();
  expect(currentTheme()).toBe("system");
});

test("a browser that keeps nothing still takes the choice", () => {
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("Not allowed");
  });
  chooseTheme("dark");
  expect([currentTheme(), root.dataset.theme]).toEqual(["dark", "dark"]);
});
