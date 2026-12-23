# Grouping pages in mixed files

Can we trust how pages are joined into invoices, without a person looking?

```
make grouping                               # count again, without any AI
make grouping SAVE=1                        # keep the counts in counts.json
doppler run -- make grouping ASK=1 SAVE=1   # after changing pieces.py or a prompt
```

## Decision

**Yes, when nothing is flagged.** In 500 mixed files with 1,689 invoices, 170 invoices were grouped wrongly or had their pages mixed up, and every one of them was flagged. So a person only needs to look at a grouping when a check failed on it, and can fix it with "join" or "split".

A wrong grouping isn't rare in untidy files, so the flag must stay. It may never be hidden to make a result look cleaner.

## Result

| | Two after each other | Three to seven | Pages out of order |
| --- | --- | --- | --- |
| Files | 240 | 200 | 60 |
| Invoices | 480 | 1,011 | 198 |
| Grouped exactly right | 446 | 942 | 131 |
| … but flagged as uncertain | 29 | 61 | 8 |
| Wrongly joined | 4 | 12 | 40 |
| Wrongly split | 31 | 61 | 51 |
| **Wrong and not flagged** | **0** | **0** | **0** |
| Pages | 690 | 1,404 | 287 |
| **Pages unaccounted for** | **0** | **0** | **0** |

One invoice can count as both joined and split.

- **Almost every wrong split in a tidy order has one cause:** a middle page with rows only, without a heading, a name or a page number. The AI finds no invoice there. It used to be called "no invoice" without a word. This test found that, and such a page is now flagged.
- **The wrong joins in a tidy order** have an invoice without a number, followed by one from the same supplier.
- **Pages out of order** aren't put back in order. The pieces are flagged.

## How it is measured

[`pieces.py`](pieces.py) draws 16 invoices, receipts and letters on 23 pages: the same supplier several times, two receipts on one page, an unrelated letter, and later pages that lack a page number, a name or even headings. The AI read each page once. It always sees one page at a time, so its answer is the same in any file, and [`measure.py`](measure.py) can combine them: each piece after each other one, 200 longer files, and 60 with their pages shuffled.

"Flagged" means a failed check that a wrong grouping causes, such as sums that don't come out. An unknown label doesn't count.

[`test_mixed_files.py`](../../api/tests/test_mixed_files.py) fails in CI when a wrong grouping isn't flagged, a page is lost, or a count changes.

## What it doesn't show

All pieces are drawn by us, in two layouts and without scans. Real files are untidier, so the *share* that is grouped right will be lower there.
