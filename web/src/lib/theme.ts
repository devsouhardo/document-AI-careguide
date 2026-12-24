/** What a person can choose. Without a choice, the site follows the device. */
export const THEMES = ["light", "dark", "system"] as const;
export type Theme = (typeof THEMES)[number];

const KEY = "theme";
/** `--paper` in both, for the bar of a phone's browser. */
export const PAPER = { light: "#f4f4f2", dark: "#0f0f0f" };

/**
 * Puts a choice on the page. It uses nothing from outside, because it also runs before anything
 * else is there, as `BEFORE_PAINT`.
 */
function put(theme: string | null, paper: typeof PAPER) {
  const { documentElement: root, head } = document;
  head.querySelector("meta[data-chosen]")?.remove();
  if (theme !== "light" && theme !== "dark") {
    delete root.dataset.theme;
    return;
  }
  root.dataset.theme = theme;
  // The first one counts, so this one goes before those that follow the device.
  const meta = document.createElement("meta");
  meta.name = "theme-color";
  meta.content = paper[theme];
  meta.dataset.chosen = "";
  head.prepend(meta);
}

/** Runs while the page is being loaded, so that it never shows the other colors first. */
export const BEFORE_PAINT = `try{(${put})(localStorage.getItem("${KEY}"),${JSON.stringify(PAPER)})}catch{}`;

const listeners = new Set<() => void>();
// In a browser that keeps nothing, the choice lasts until the page is left.
let unkept: Theme | null = null;

export function currentTheme(): Theme {
  let kept: string | null = unkept;
  try {
    kept ??= localStorage.getItem(KEY);
  } catch {}
  return THEMES.find((one) => one === kept) ?? "system";
}

export function chooseTheme(theme: Theme) {
  try {
    if (theme === "system") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, theme);
    unkept = null;
  } catch {
    unkept = theme;
  }
  changed();
}

function changed() {
  put(currentTheme(), PAPER);
  for (const listener of listeners) listener();
}

/** Also hears a choice that is made in another tab. */
export function onTheme(listener: () => void) {
  if (listeners.size === 0) window.addEventListener("storage", changed);
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) window.removeEventListener("storage", changed);
  };
}
