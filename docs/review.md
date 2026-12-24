# Review

`/review?id=…` asks one question at a time about the values that couldn't be confirmed, with the evidence beside it. The parts are in [`web/src/app/review/`](../web/src/app/review/).

- **What is asked.** [`questions.ts`](../web/src/app/review/questions.ts) picks the same items that `to_review` [counts](documents.md#the-list), in reading order: corrections that no longer fit, doubts about an invoice as a whole, then its values. There is no way to accept the whole file at once.
- **While the file is being read**, only corrections that no longer fit are asked about, because [other pages can still settle a value](documents.md#results). The page says so, shows what was read so far under "All values", and begins by itself when the file is finished. The same happens when someone has the file read again during a review. A half-typed fix stays when its value can be found again for certain: the same text of the same field, at the same spot. Otherwise it is dropped, so that it never ends up on another value.
- **Lines without column headings**, as on a till receipt, are one question for each invoice. It shows every line, and the values that the answer covers are links: choosing one asks about it alone, so it can be fixed, and then the rest is asked again. Accepting names exactly the values that were shown. A value with a failed check is never among them, and gets a question of its own.
- **The same supplier on several invoices** is one question for each name in a file. It lists the invoices that the answer covers, and choosing one asks about it alone. After the answer, the page names the invoices that it settled. Under "All values", and with the results, each of them says "Settled by your answer about invoice 1", and not that it is confirmed. [What counts as the same](corrections.md#the-same-supplier-on-several-invoices) is strict, so `ACME LTD` and `Acme Ltd` are two questions.
- **The reason** is the detail of each failed check, such as "The lines add up to 24.00, not 26.00". When two readings disagree, that detail has both.
- **The spot.** `GET /documents/{id}/pages/{n}/image` gives a link to the page's picture that works for 15 minutes. The mark is drawn from the value's `box`, which is in fractions of that same picture, so it also fits scans that were straightened and pages that are stored sideways. Without a box the whole page is shown and the reason said; a spot is never guessed. For a spreadsheet, the row is shown with its cell marked.
- **An address can name one value**, as `invoice`, `field` and `line`. The page then opens there. The [search](search.md) links to it that way.
- **What an agent suggests** is below the answers, marked with the name of its key: what was read, what it would put there and why. Its words are shown as plain text. "Use this instead" makes it a [correction by the person](corrections.md#suggestions-of-agents), and "Dismiss" takes it away and leaves the question. In a joint question, it only says for which value there is a suggestion. Choosing that value shows it alone, so nobody accepts it for the others.
- **Answers** go to [`PATCH /invoices/{id}`](corrections.md). The invoice that comes back has been checked again, so fixing one value can settle others. If someone changed it in the meantime, the page shows it as it is now and asks again.

## Keys

| Key | Does |
| --- | --- |
| A | Accept |
| F | Fix. Enter saves, Escape goes back |
| S | Skip. Skipped ones are offered again at the end |

A suggestion has no key, so that nobody accepts one by habit. Tab goes to the usual answers first and then to its buttons.

The keys work while the question has the focus, which it gets when it appears. So a screen reader reads each new question, and typing elsewhere is safe. A key that is held down answers only once, because the next question hasn't been seen.
