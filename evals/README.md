# Evals

Measures how well the system reads real documents, using live AI. These runs cost quota, so CI never starts them. The scorer itself needs no AI, and CI tests it.

The files and their sources are in [`data/SOURCES.md`](data/SOURCES.md).

## Running one

```
doppler run -- make eval                 # the tuning set
doppler run -- make eval SET=unseen
make eval-compare BEFORE=evals/runs/one.json AFTER=evals/runs/two.json
```

- Scans and photos are read with OCR first, which needs `OCR_PROCESSOR` and a Google Cloud login. What it read is saved in `runs/ocr/`, so no page is sent twice.
- Spreadsheets need no AI. A page without text counts as read and empty, so its values are missed.
- The score is saved in `runs/` with its commit, prompt and model. Commit your code first: a run refuses to start with unsaved changes.
- Every reply is saved in `runs/replies/`. The same page with the same prompt, model and format is never asked about twice, so a second run makes no AI calls.
- When the AI's limit runs out, or it stays busy, the run stops without a score. Run the same command later, and it goes on from there.
- A run on the unseen set never shows or saves which values were wrong, only the counts.

## The final evaluation

[`report.md`](report.md) holds the numbers to quote. They come from one run of the whole system on the unseen set:

```
doppler run -- make final     # needs OCR_PROCESSOR and a Google Cloud login too
make report
```

Unlike `make eval`, it goes through the upload, the worker, the database and the further readings by other models, so it also says how long a file takes and how many succeed. It then corrects values, reads every file again, and counts the corrections that are lost. The trap files in `fixtures/` are read too, and counted apart.

If a daily limit stops it, run the same command the next day at the same commit, and it goes on. Each commit has a database of its own.

## Without any AI

[`planted/`](planted/README.md) plants mistakes in correct readings and counts what the checks notice. It runs in CI.

[`grouping/`](grouping/README.md) combines known invoices into mixed files and counts how their pages are grouped. It runs in CI too.

[`comparisons/`](comparisons/README.md) plants differences between two files and counts what the comparison finds, misses and falsely reports. It runs in CI too.

[`search/`](search/README.md) runs known searches and reports what they find. It uses saved vectors, and runs in CI too.

[`agents/`](agents/README.md) gives an AI agent real tasks and traps, and checks its answers. CI checks the saved ones, and live runs are started by hand.

[`large/`](large/README.md) puts one file of 1,000 pages through the whole system, and kills the worker in the middle. The AI is a stand-in, so it says nothing about accuracy. It takes over an hour and runs by hand.

## On the live site

Upload a file from `fixtures/` that has an `.answers.json`, wait until it is done, and copy its ID from the address:

```
doppler run --config prd -- make live-report DOCUMENT=the-id
```

It only reads the live database, and saves when the first and last task of each stage was done, the AI requests, every page's outcome and every mistake in `runs/`. The first one is [15 pages on 23 December 2026](runs/live-2026-12-23-mixed-15.md). The same file was read [twice more](runs/live-2026-12-23-again.md) after changes, and [twice again](runs/live-2026-12-24-limits.md) after the wait for Google's limit got shorter.

## One question, answered

[`readings/`](readings/README.md) compares reading a scan from the picture alone with also showing the AI what OCR read.

## What is scored

[`score.py`](score.py) compares every labelled value of a file with what the system found: the eight fields of each invoice, and the four of each line.

| Outcome | The label | The system |
| --- | --- | --- |
| `right` | A value | The same value |
| `right` | Nothing printed | Empty |
| `missed` | A value | Empty |
| `wrong` | A value | A different value |
| `invented` | Nothing printed | A value |

- Values are compared by meaning. `1,250.00` is `1250`, and `ACME, Inc.` is `Acme Inc`. An invoice number may differ only in case, spaces and the kind of dash.
- A value the system calculated wasn't read, so it counts as empty.
- Invoices and lines are matched by content, most alike first. Order only settles ties.
- An invoice the system overlooked counts as `missed` for each value it has. An extra one counts as `invented` for each of its values.
- Fields nobody labelled are named in the label's `not_labelled`, and aren't scored.

## The two numbers that matter

- **Silent errors:** values that are not right and not flagged, out of all values not flagged. These are the mistakes nobody would look for. An overlooked invoice is silent, because no flag points at it.
- **Sent to review:** the share of values flagged for a person. Several of them can be [one question](../docs/documents.md#the-list), which this share doesn't show.

They are always shown together, because either one alone is easy to cheat. Flagging everything gives no silent errors and 100% review.

## The range

Each percentage comes with its counts and a 95% range. Mistakes cluster in bad documents, so the range comes from redrawing whole documents, not values. When no mistake was seen, the range says how common affected documents could still be: with 20 documents, up to 14%.

## Causes

Each mistake gets the first step that lost the right value:

| Cause | Meaning |
| --- | --- |
| `file_text` | The PDF's own text doesn't hold the value |
| `ocr` | OCR didn't give the value |
| `checks` | The AI copied the right text, and our own code turned it into something else, or nothing |
| `grouping` | The invoice was joined, split or overlooked while others in the file were found |
| `reading` | The text was there, and the AI still got it wrong |
| `not_known` | The run didn't keep the page text, so nobody can say |

## When a score looks wrong

Check the scorer first. If it is wrong, add the case to [`test_score.py`](../api/tests/test_score.py), then fix it.
