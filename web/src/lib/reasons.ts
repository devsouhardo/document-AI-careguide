/**
 * The checks say why they doubt a value in words for whoever works on them, and for agents. These
 * are the ones that someone who only looks at an invoice wouldn't understand. The rest, such as
 * "The lines add up to 24.00, not 26.00", stays as it is.
 */
const PLAIN: [said: RegExp, plain: string][] = [
  [/^There is no label beside this value$/, "Nothing printed beside it says what it is"],
  [/^(".+") isn't a label we know for this value$/, "The words beside it are $1, which may mean something else"],
  [/^It stands beside (".+"), which is something else$/, "It is printed beside $1, so it may be something else"],
  [
    /^It stands under (?:the column heading )?(".+"), which is something else$/,
    "It is printed under $1, so it may be something else",
  ],
  [/^There is no column heading above this value$/, "No column heading says what it is"],
  [/^(".+") isn't a column heading we know$/, "There is a column $1, which may mean something else"],
  [/^(".+") isn't a heading we know for this value$/, "The heading is $1, which may mean something else"],
  [/^(".+") can also mean something else$/, "The heading is $1, which can also mean something else"],
  [/^It could be printed without a label$/, "It may be on the page without a word beside it that says what it is"],
  [/^It has no label, and no amount beside it$/, "It isn't printed beside an amount, so it may be something else"],
  [/^The page has the label (".+"), but no value$/, "The page says $1, but nothing was found beside it"],
  [/^Nothing stands here$/, "No text was found at this spot"],
  [/^The AI read (.+), but OCR read (.+)$/, "It was read twice, once as $1 and once as $2"],
  [/^The AI read (.+), but OCR didn't find that here$/, "It was read twice, and only one of the two found $1 here"],
  [/^The AI and OCR both read (.+), but OCR is only .+ sure$/, "$1 is hard to read here, so it may be wrong"],
  [/^The AI gave (.+), which isn't printed on this page$/, "$1 was read, but it isn't printed on this page"],
  [
    /^Two readings agree, so the document's own numbers don't add up$/,
    "It was read twice with the same result, so the mistake may be in the invoice itself",
  ],
  [/^The line has no (.+) to work it out with$/, "The line has no $1, so its amount couldn't be worked out again"],
  [/^Only the sum of the lines can prove an amount$/, "Only the sum of the lines could confirm it"],
];

/** What a check found, for someone who doesn't know how the checks work. */
export function plainly(detail: string): string {
  const [said, plain] = PLAIN.find(([one]) => one.test(detail)) ?? [];
  return said && plain ? detail.replace(said, plain) : detail;
}
