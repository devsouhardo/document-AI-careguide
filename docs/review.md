# Review

`/review?id=…` asks one question at a time about the values that couldn't be confirmed, with the evidence beside it. The parts are in [`web/src/app/review/`](../web/src/app/review/).

- **What is asked.** [`questions.ts`](../web/src/app/review/questions.ts) picks the same items that `to_review` [counts](documents.md#the-list), in reading order: corrections that no longer fit, doubts about an invoice as a whole, then its values. There is no way to accept them all at once.
- **The reason** is the detail of each failed check, such as "The lines add up to 24.00, not 26.00". When two readings disagree, that detail has both.
- **The spot.** `GET /documents/{id}/pages/{n}/image` gives a link to the page's picture that works for 15 minutes. The mark is drawn from the value's `box`, which is in fractions of that same picture, so it also fits scans that were straightened and pages that are stored sideways. Without a box the whole page is shown and the reason said; a spot is never guessed. For a spreadsheet, the row is shown with its cell marked.
- **Answers** go to [`PATCH /invoices/{id}`](corrections.md). The invoice that comes back has been checked again, so fixing one value can settle others. If someone changed it in the meantime, the page shows it as it is now and asks again.

## Keys

| Key | Does |
| --- | --- |
| A | Accept |
| F | Fix. Enter saves, Escape goes back |
| S | Skip. Skipped ones are offered again at the end |

They work while the question has the focus, which it gets when it appears. So a screen reader reads each new question, and typing elsewhere is safe. A key that is held down answers only once, because the next question hasn't been seen.
