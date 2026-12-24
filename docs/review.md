# Review

`/review?id=…` asks one question at a time about the values that couldn't be confirmed, with the evidence beside it. The parts are in [`web/src/app/review/`](../web/src/app/review/).

- **What is asked.** [`questions.ts`](../web/src/app/review/questions.ts) picks the same items that `to_review` [counts](documents.md#the-list), in reading order: corrections that no longer fit, doubts about an invoice as a whole, then its values. There is no way to accept the whole file at once.
- **How it is asked.** Every item is a full question, from [`wording.ts`](../web/src/app/review/wording.ts), and names the invoice by its supplier and page. It says what to compare, and its answers say what they do:

  | What is asked about | Question | `A` | `F` |
  | --- | --- | --- | --- |
  | A printed value | Is this the right total? | Yes, it's right | No, change it |
  | A value that was worked out | No total is printed. Is this one right? | Yes, it's right | No, change it |
  | Nothing is printed | Is there really no customer on this invoice? | Yes, there is none | No, type it in |
  | It couldn't be read | What is the invoice date? | Leave it empty | Type it in, the main answer |
  | The same supplier on several invoices | Is this the right supplier for all 3 invoices? | Yes, for all 3 | Choose the wrong one instead |
  | Lines without column headings | Are these lines right? | Yes, all of them | Choose the wrong one instead |
  | A doubt about the whole invoice | Is this invoice right as it is? | Yes, it's fine | On the page of the file |
  | No lines were found | Does this invoice really have no lines? | Yes, there are none | Only by reading the file again |
  | A correction that no longer fits | Do you still need this correction? | Remove this note | Under "All values" |
- **While the file is being read**, only corrections that no longer fit are asked about, because [other pages can still settle a value](documents.md#results). The page says so, shows what was read so far under "All values", and begins by itself when the file is finished. The same happens when someone has the file read again during a review. A half-typed fix stays when its value can be found again for certain: the same text of the same field, at the same spot. Otherwise it is dropped, so that it never ends up on another value.
- **Lines without column headings**, as on a till receipt, are one question for each invoice. It shows every line, and the values that the answer covers are links: choosing one asks about it alone, so it can be fixed, and then the rest is asked again. Accepting names exactly the values that were shown. A value with a failed check is never among them, and gets a question of its own.
- **The same supplier on several invoices** is one question for each name in a file. It lists the invoices that the answer covers, and choosing one asks about it alone. After the answer, the page names the invoices that it settled. Under "All values", and with the results, each of them says "Settled by your answer about invoice 1", and not that it is confirmed. [What counts as the same](corrections.md#the-same-supplier-on-several-invoices) is strict, so `ACME LTD` and `Acme Ltd` are two questions.
- **The reason** is under "Why you're asked": the detail of each failed check, such as "The lines add up to 24.00, not 26.00". When two readings disagree, that detail has both. Details that only make sense to someone who knows the checks are put in plain words by [`reasons.ts`](../web/src/lib/reasons.ts), here and with the results. Agents get them as the checks wrote them.
- **The spot.** `GET /documents/{id}/pages/{n}/image` gives a link to the page's picture that works for 15 minutes. The mark is drawn from the value's `box`, which is in fractions of that same picture, so it also fits scans that were straightened and pages that are stored sideways. Without a box the whole page is shown and the reason said; a spot is never guessed. For a spreadsheet, the row is shown with its cell marked.
- **An address can name one value**, as `invoice`, `field` and `line`. The page then opens there. The [search](search.md) links to it that way.
- **What an agent suggests** is below the answers, marked with the name of its key: what was read, what it would put there and why. Its words are shown as plain text. "Use this instead" makes it a [correction by the person](corrections.md#suggestions-of-agents), and "Dismiss" takes it away and leaves the question. In a joint question, it only says for which value there is a suggestion. Choosing that value shows it alone, so nobody accepts it for the others.
- **Answers** go to [`PATCH /invoices/{id}`](corrections.md). The invoice that comes back has been checked again, so fixing one value can settle others. If someone changed it in the meantime, the page shows it as it is now and asks again.

## Keys

| Key | Does |
| --- | --- |
| A | Keep what is shown |
| F | Type another value. Enter saves, Escape goes back |
| S | Skip. Skipped ones are offered again at the end |

A suggestion has no key, so that nobody accepts one by habit. Tab goes to the usual answers first and then to its buttons.

The keys work while the question has the focus, which it gets when it appears. So a screen reader reads each new question, and typing elsewhere is safe. A key that is held down answers only once, because the next question hasn't been seen.
