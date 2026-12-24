import { expect, test } from "vitest";

import { plainly } from "./reasons";

test("says what a check found without the words of the checks", () => {
  expect(plainly("The AI read 7, but OCR read 1")).toBe("It was read twice, once as 7 and once as 1");
  expect(plainly('It stands under the column heading "Qty", which is something else')).toBe(
    'It is printed under "Qty", so it may be something else',
  );
  expect(plainly("The AI and OCR both read 7.00, but OCR is only 61% sure")).toBe(
    "7.00 is hard to read here, so it may be wrong",
  );
});

test("keeps what is plain already, and the text of the document as it is", () => {
  const sum = "The lines add up to 24.00, not 26.00";
  expect(plainly(sum)).toBe(sum);
  expect(plainly(`The page has the label "$1 $& off", but no value`)).toBe(
    `The page says "$1 $& off", but nothing was found beside it`,
  );
});
