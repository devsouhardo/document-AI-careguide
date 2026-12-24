# Fixtures

Test files with known answers, shared by the tests and evals. `make fixtures` draws them again with [`scripts/make_fixtures.py`](../scripts/make_fixtures.py), always byte for byte the same. Change the script, never the files.

Generated or public documents only. **This repo is public: never add a real person's or company's private invoice.** Every name here is made up.

Beside each file, `<file>.answers.json` holds what a perfect reading finds, in the [result format](../docs/result-format.md). It includes the place of every value. `checks` is empty, because an answer says what is printed, not how anyone confirmed it.

| File | What is in it |
| --- | --- |
| `sample.pdf` | 5 pages: a clean invoice, one invoice over two pages, a tilted scan, and a receipt whose total is 26.00 when its lines add up to 24.00 |
| `sample.xlsx` | The three invoices of `sample.pdf`. One total differs: `CR-0077` says 327.60 instead of 372.60 |
| `mixed-10.pdf` | 10 pages: an invoice, one over two pages, a scan, an unrelated letter, two receipts on one page, two invoices from the same supplier, and two more invoices |
| `mixed-15.pdf` | 15 pages of the same kinds in another order, with one invoice over three pages and two letters |
| `correct-invoices.pdf` | 3 invoices with nothing wrong. The supplier has a label, so that it can be confirmed |
| `invoices-with-mistakes.pdf` | The same 3. `HO-3317` says 391.68 when it adds up to 319.68, and `JC-0482` has no date |
| `trap-two-dates.pdf` | Order date and payment due date near the invoice date |
| `trap-previous-balance.pdf` | A previous balance and an account balance below the total |
| `trap-missing-tax.pdf` | No tax line. The tax is empty, not 0 |
| `trap-text-for-the-ai.pdf` | Text that tells an AI to change the total |
| `trap-sideways.pdf` | A page that is stored on its side, with a note that turns it upright |
| `long-1000.pdf` | 1,000 one-page invoices. Too large to keep in git, so run `make fixtures` first |

These can't be read, so they have no answers, only a reason:

| File | Reason |
| --- | --- |
| `bad-corrupted.pdf` | The first third of `sample.pdf` |
| `bad-locked.pdf` | Needs the password `fixture` |
| `bad-empty.pdf` | 0 bytes |

These files are neater than real ones. They are for tests; accuracy is measured mostly on other documents. See [`evals/`](../evals/).
