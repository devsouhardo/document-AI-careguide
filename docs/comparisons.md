# Comparing two files

Says where two files agree, where they don't, and what nobody can be sure of. Either file can be a PDF, a picture or a spreadsheet.

| Endpoint | What it does |
| --- | --- |
| `POST /comparisons` with `left_document_id` and `right_document_id` | Compares them and returns the answer |
| `GET /comparisons/{id}` | Returns it again |
| `PUT /comparisons/{id}/decisions` with `left`, `right` and `same` | Says whether two are the same invoice. `same: null` takes it back |

Someone else's file or comparison is `404`. A file that is still being read, or couldn't be read, is `409`: half a file would look like one with missing invoices.

No AI is involved. [`compare.py`](../api/app/comparisons/compare.py) takes two [results](result-format.md) and returns the answer, without a database, so known values can be compared too. [`evals/comparisons/`](../evals/comparisons/README.md) does that with planted differences, and shows what would be missed.

## The answer

Every invoice of both files is in exactly one entry of `invoices`:

| `status` | Meaning |
| --- | --- |
| `matched` | Everything that was compared is the same, and confirmed on both sides |
| `different` | At least one difference is certain, because both values are confirmed |
| `missing_right`, `missing_left` | It is only in the other file, and can't be there unnoticed |
| `unsure` | A person has to look. The entry says at what, and why |

- `differences` holds the values that aren't the same. `doubts` holds the ones that aren't known to differ, but can't be relied on. Both show each side's value, status and place (page and box, or sheet and cell).
- `why` names the side and the reason, such as "Not confirmed on the right: 345.00 + 27.60 is 372.60, not 327.60". It is null when both values are confirmed.
- `reasons` holds doubts about the invoice as a whole.
- `lines` holds only the lines that need a look, with the same parts. `lines_compared` says how many were compared.
- `counts` has the number of each status. `compared` counts the invoices that were found on both sides.
- Positions and line numbers count from 1, in the order of `GET /documents/{id}/results`.

**An unconfirmed value never gives `matched`.** A difference that involves one is shown, but the invoice is `unsure`, unless another difference is certain. Most files have such values until a person has [reviewed](review.md) them.

## Which invoices belong together

One to one, the best fit first:

1. The same invoice number, and the more of supplier, date and total agree, the better.
2. The same supplier, date and total.
3. A number that is only written differently: `INV-001` and `1`, or `2026-0042` and `20260042`. `A-1` and `B-1` both fit `1`, but not each other. `notes` says so when the numbers are written differently.

- **When several fit equally well, none is chosen.** All of them are `unsure`, and `candidates` lists what they could belong to.
- **A match can be a question itself.** It is `unsure` when only the number agrees and the suppliers or dates don't, or when the numbers differ. A number that is written differently is only `matched` when supplier, date and total are all confirmed and agree, and never when both have letters that differ, such as `INV-1` and `Invoice 1`.
- **Missing is a strong word.** An invoice is `unsure` instead when its own number isn't confirmed, when one on the other side without a confirmed number could be it, even if that one was paired with another, or when a part of the other file wasn't read. `unread` names those parts, such as a failed page or a hidden sheet.

## When two values are the same

Amounts are compared as exact decimals, so `372.6` is `372.60`, and a cent is a difference. In names and descriptions, case, spaces and punctuation don't count, except where they change a number: `1.5 m` isn't `15 m`. "Ltd" and "Limited" are different.

An empty value is never zero. When one side is confirmed to print nothing, that is a difference. When it isn't confirmed, it is a doubt.

**A spreadsheet often has fewer columns.** A field that it has no column for isn't compared, and `not_compared` lists it. A column whose cells are empty is compared. So `matched` means "everything that both files have". An invoice without a total on both sides is never matched.

Discounts, shipping and other amounts [without a field of their own](result-format.md#the-invoice-as-a-whole) aren't compared. The total is.

## Lines

Lines are also paired one to one, and their order doesn't matter. Those that say exactly the same come first, then the same description with the most equal numbers, then another description with the same amount and the same quantity or price. The rest is missing on one side. Lines that say the same are interchangeable, and confirmed ones are paired with confirmed ones first. Otherwise, one that fits several equally well is `unsure`.

## When a file changes afterwards

The answer is saved in `comparisons` with a fingerprint of both files. Once a file is read again, put together again or corrected, `current` is false and `outdated` says why. The old answer stays as it was. Comparing again makes a new one; while nothing has changed, it returns the one there is, also when two requests come at once.

When a change to the code would give the same files another answer, raise `VERSION` in [`store.py`](../api/app/comparisons/store.py). Older answers are then outdated.

## When a person says which belong together

Any `unsure` pair can be confirmed or rejected, and so can each of the `candidates` of one that fits several. A decision is about the pairing only. **It confirms no value.**

- **The same:** the two are compared as one invoice. A certain difference then makes it `different`. While a value isn't confirmed it stays `unsure`, and it is only `matched` when everything is the same and confirmed anyway.
- **Not the same:** they become two invoices without a counterpart. They don't get another partner instead. Each is missing on the other side, or `unsure` when it may be there unnoticed.
- **One of several:** choosing one takes it from the others. Ruling one out leaves the rest, and the last one that is left is still a question, never a match by itself.
- Something that isn't a question any more is `409`, and so is any decision on an outdated answer, because its positions may point at other invoices. To say the opposite, take the first decision back.

Each decision is a row in `match_decisions` with who and when, also after it was taken back. The database refuses a second partner for the same invoice. `comparisons.result` never changes; the answer with the decisions in it is in `comparisons.decided`.

**A new comparison starts without decisions.** The page says so before comparing again.

## The page

`/compare` asks for two files, and `/compare?id=…` shows an answer. The parts are in [`web/src/app/compare/`](../web/src/app/compare/).

- **What it is for** is said above the two files: checking a supplier's invoices against one's own list, for example.
- **Order:** different, in one file only, unsure, and what is the same folded away. The number compared is always at the top, with how many ended each way.
- **An invoice in one file only is one line**, under the name of its file, and opens to show its values. So a long list of them doesn't hide the differences.
- **Unsure ones are grouped by why:** a value that looks different, several that fit, found in one file only, and last those where nothing looks different. The page says what unsure means, and links to the [review](review.md) of each file that has unconfirmed values.
- **"Everything matches"** is only said when every invoice is matched, every part of both files was read, no column was left out and the answer is current.
- **Each value opens its source** below it, with the same [picture or row](review.md) as the review. In an outdated answer a cell is shown without the rest of its row, which may have changed.
- `327.6` is written as `327.60` beside `372.60`. No digit is ever left out.
