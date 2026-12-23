# Planted differences

Shows which differences between two files the [comparison](../../docs/comparisons.md) would miss, and what it asks about for nothing. It takes known, correct values, makes a second file from them, changes something, and compares the two. No file is read, so a reading mistake can't hide a matching one. It asks no AI and runs in CI.

```
make comparisons           # show the counts, and everything to look at
make comparisons SAVE=1    # keep them in counts.json and REPORT.md
```

The latest counts are in [`REPORT.md`](REPORT.md). [`cases.py`](cases.py) makes the files, and [`measure.py`](measure.py) scores the answers.

## The files

The values are the answers of `sample.pdf`, `mixed-10.pdf` and `mixed-15.pdf`, and the labels of the tuning set, with at most 15 lines for each invoice. Never the unseen set. Receipts whose number and supplier nobody labelled are left out, because nothing could pair them.

One file is always a PDF. The other is a PDF, a spreadsheet with a row for each line, or one with a row for each invoice. Those have fewer columns. Every case is scored both ways round, and the worse answer counts.

There are two rounds. In the first every value is confirmed. In the second 1 in 25 isn't, and half of the changed ones aren't.

## What is planted

- **One value:** swapped digits, a moved decimal point or one cent in every amount. Another date, name, letter, currency or digit of the invoice number. Another quantity with the same amount. A value that is left out, or a zero where nothing was.
- **Invoices and lines:** a missing one, an extra one, and one that is there twice.
- **Nearly the same on purpose:** two invoices of one supplier with the same total and another date or number, or only one other digit in the number, and two lines that differ in one digit. Both are there, one is missing, one is a cent off, or each file has another one.
- **Several at once**, with the invoices and lines in another order and the values written differently.
- **Nothing that matters:** another order, `1.234,50` for `1234.5`, `14.03.2026` for `14 March 2026`, names in capitals, and invoice numbers that are written differently. None of it may be reported.

Three for each kind and field in each file, and always the same ones.

## How it is counted

| What became of a difference | Meaning |
| --- | --- |
| Certain | The invoice is `different` or missing, and the answer names the right value or line |
| Unsure | It is shown, and a person has to decide |
| Couldn't be compared | The spreadsheet has no such column, and the answer says so in `not_compared` |
| **Missed** | The invoice is `matched`, or it is reported without a word about this difference |

An equal invoice should be `matched`. When it is `unsure`, that costs a person's time. When it is `different`, missing or matched with another one, that is a false report. So is a match with a value that isn't confirmed.

## In CI

[`test_planted_comparisons.py`](../../api/tests/test_planted_comparisons.py) fails when anything is missed or falsely reported, when less is certain or matched than in `counts.json`, or when an equal invoice is a question without a reason in `QUESTIONS`. If fewer certain answers are a deliberate trade, save the new counts and say why in the pull request.

It also breaks the comparison on purpose, to see that the scorer notices. And it reads `sample.pdf` and `sample.xlsx` with the real steps and the saved replies, and scores that answer the same way.

## What it doesn't show

- How often such differences happen, or how often files are read wrongly. `make eval` measures the reading.
- Discounts, shipping and other amounts without a field of their own. They aren't compared.
- What happens with a wrong value that isn't confirmed, a failed check on a whole invoice, or a part of a file that couldn't be read. Every value here is right, only sometimes not confirmed. [`test_comparisons.py`](../../api/tests/test_comparisons.py) tests examples of when these hold back an answer.
