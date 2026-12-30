# Planted mistakes

Shows which mistakes the checks would miss. It takes the tuning files as the AI and OCR really read them, changes one thing, and looks whether anyone would be sent to it. It asks no AI, so it covers many cases and runs in CI.

```
make planted           # show the counts, and every mistake that wasn't noticed
make planted SAVE=1    # keep them in counts.json and REPORT.md
```

The latest counts are in [`REPORT.md`](REPORT.md).

## What is planted

| Kind | The change |
| --- | --- |
| Wrong digit | One digit of a number, a date or an invoice number |
| Wrong digit in both readings | On a scan, the AI and OCR misread the same digit |
| Wrong digit in OCR | On a scan, only OCR misreads. The value is right, but a person must still look |
| Another number, another date | One that does stand on the page, but means something else |
| Swapped fields | Two values of one invoice or line |
| Removed value | A value that is printed is given as not printed |
| Dropped line, repeated line | One line of an invoice |
| Receipt, wrong quantity, description or unit price | In lines without column headings: a value of another line, a description with a word too few or with the quantity in it, the quantity or the amount as the unit price |
| Receipt, line of the other one | A line moved or copied to the other receipt on the page |
| Merged invoices | Two on one page, or one that loses its heading and joins the page before |

At most two of a kind for each field on each page, and always the same ones. Of the receipt mistakes every one is planted, because few files have such lines.

## What counts as noticed

- **The changed value needs review.** This includes values that needed it before.
- **When an invoice or line is gone or added**, nothing is left there to carry a flag. Then the invoice on that page must have a failed check that it didn't have before.
- A change is only counted when it makes a value wrong. `1.50` for `1.5` isn't a mistake.

It says nothing about how often the AI makes such mistakes. `make eval` measures that.

## In CI

[`test_planted.py`](../../api/tests/test_planted.py) fails when a kind gets through more often than in `counts.json`, or when more right values are flagged. If that is a deliberate trade, save the new counts and say why in the pull request.

## What it changed

The first run missed 126 of 2,817, some only because of how they were counted. The real gaps are closed:

| Got through | Now |
| --- | --- |
| The AI and OCR misread the same digit of an invoice number or date | On a scan, both went to review every time. Now only when OCR is less than 95% sure, see below |
| Both misread a subtotal by one cent | The one-cent allowance is gone where nothing was rounded |
| A quantity left out under a heading that can also mean the amount | A number that stands in the line and wasn't read is flagged |
| The date of another receipt on the same page | Two invoices on a page can't claim the same date, number or sum |
| A number that isn't printed changed how `63.636` was understood | Only printed numbers say which decimal mark is used |

## What gets through on purpose

Until December 2026 an invoice number or date on a scan always went to a person. Most of those questions were about right values, so now two readings that agree are enough when OCR is at least 95% sure. A digit that both misread gets through then, and the report shows how many of the planted ones do. The plant keeps OCR as sure of the wrong digit as it was of the right one, which is the worst case.
