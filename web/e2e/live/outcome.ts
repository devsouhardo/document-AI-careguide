import type { DocumentStatus } from "../../src/lib/documents";

/** Our own words for a limit that was reached, from `limits.py`, `ocr.py` and `uploads.py`. */
const LIMITS = [
  /^Today's free AI readings are used up/,
  /^You've reached today's limit of \d+ (pages|files)/,
  /^This month's limit for reading scans is reached/,
];

/**
 * Why a limit kept the file from being read, or null when none did. Then nobody knows whether the
 * site works, which is neither a pass nor a failure. Any other problem is a failure.
 */
export function limitReached(file: Partial<DocumentStatus>): string | null {
  const said = [file.paused_until ? file.paused_why : null, file.error];
  said.push(...(file.pages ?? []).map((page) => page.detail));
  return said.find((why) => why && LIMITS.some((limit) => limit.test(why))) ?? null;
}
