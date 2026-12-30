# The final evaluation

30 documents that nothing was tuned on, read by the whole system with live AI on 2026-12-30, at commit `a2cf98d`. Every number about them comes from [`final-2026-12-30-a2cf98d.json`](runs/final-2026-12-30-a2cf98d.json), and `make report` writes this page from it. They were read once before, on 2026-12-24. In between, nobody looked at what went wrong with them.

## In short

- **1 silent error** among the values that nobody was asked to check: 1 of 124 (1%), 0% to 2%.
- **1 invented value.** A person was asked about 1 of 1.
- **610 of 648 (94%), 89% to 97%** of the values were right.
- **524 of 648 (81%), 67% to 90%** were sent to a person, most of them right: 487 of 524 (93%).
- On photos of receipts, 14 of 15 (93%) of the totals were right.
- **It still asks far too often to save much work on files like these.** It would rather ask than be wrong: few silent errors, many questions.
- **The new checks helped less here than on the files they were tuned on.** They were chosen on 12 public files, where 23% of the values now go to a person instead of 63%. These 30 files show what that is worth elsewhere:

| | [2026-12-24](runs/final-2026-12-24-33a900a.json) | 2026-12-30 |
| --- | --- | --- |
| Right values | 541 of 648 (83%) | 610 of 648 (94%) |
| Sent to a person | 567 (88%) | 524 (81%) |
| Silent errors | 1 | 1, the same one |
| Questions left | 460 | 377 |

- **Photos gained the most.** 94% of their values were right, and 62% before. The likely reason is that `25.000` is now read as thousands when the rest of the receipt shows it.
- **The third AI model never answered.** Google returned an error for all its requests that day. Pages that it should have read went to a person instead, as they would on the live site.

## The three promises

| Promise | Result |  |
| --- | --- | --- |
| No invented values | **Not kept** | 1 invented |
| No silent errors in the trap files | Kept | 0 silent errors |
| No lost corrections | Kept | 0 lost |

## Values

|  | Files | Values | Right | **Silent errors**, of the unflagged | Sent to review | Invented | Invented silently |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Digital PDF | 9 | 347 | 324 of 347 (93%), 84% to 97% | 1 of 34 (3%), 0% to 6% | 313 of 347 (90%), 75% to 99% | 1 | 0 |
| Scan | 5 | 64 | 64 of 64 (100%), 55% to 100% | 0 of 30 (0%), 0% to 95% | 34 of 64 (53%), 20% to 100% | 0 | 0 |
| Photo | 15 | 217 | 203 of 217 (94%), 84% to 99% | 0 of 47 (0%), 0% to 28% | 170 of 217 (78%), 68% to 88% | 0 | 0 |
| Spreadsheet | 1 | 20 | 19 of 20 (95%) | 0 of 13 (0%) | 7 of 20 (35%) | 0 | 0 |
| **All** | 30 | 648 | 610 of 648 (94%), 89% to 97% | 1 of 124 (1%), 0% to 2% | 524 of 648 (81%), 67% to 90% | 1 | 0 |

- **Silent error:** a value that is wrong, missing or invented, and that nobody was asked to check. Its share is counted among the values that weren't flagged, because those are the ones a person would trust.
- **Sent to review:** a person is asked about the value before it counts.
- **Invented:** nothing is printed there, and the system gave a value.
- **The range** is where the true share most likely lies, with 95% certainty. Mistakes come together in bad documents, so whole documents are drawn again and not values. With 30 documents the ranges are wide: even no silent error at all would not prove a very low rate.

### Every silent error

| Kind of file | File | Field | What happened | First step that lost it |
| --- | --- | --- | --- | --- |
| digital | `previous-balance.pdf` | `customer` | wrong | reading |

The file and the field are all that was saved. Nobody looked at the values, because the system may not be tuned on these files.

### Every mistake, by cause

| First step that lost the value | Mistakes | Flagged | Silent |
| --- | --- | --- | --- |
| checks | 33 | 33 | 0 |
| reading | 5 | 4 | 1 |

| Cause | The right value was lost |
| --- | --- |
| `file_text` | In the text of the PDF: it isn't there |
| `ocr` | By OCR: it isn't in what OCR read |
| `reading` | By the AI, although the text was there |
| `grouping` | Because pages were put together wrongly |
| `checks` | By our own code: the AI copied the text, and it was understood as something else, or not at all |

## Fields

Right values, of all that are labelled. "none" means that no such file has a label for the field.

| Field, right values | Digital PDF | Scan | Photo | Spreadsheet | **All** |
| --- | --- | --- | --- | --- | --- |
| `invoice_number` | 11 of 11 (100%) | 5 of 5 (100%) | none | 1 of 1 (100%) | 17 of 17 (100%) |
| `invoice_date` | 8 of 11 (73%) | 5 of 5 (100%) | none | 1 of 1 (100%) | 14 of 17 (82%) |
| `supplier` | 10 of 11 (91%) | 5 of 5 (100%) | none | 0 of 1 (0%) | 15 of 17 (88%) |
| `customer` | 7 of 10 (70%) | 5 of 5 (100%) | none | 1 of 1 (100%) | 13 of 16 (81%) |
| `currency` | 11 of 11 (100%) | 5 of 5 (100%) | none | 1 of 1 (100%) | 17 of 17 (100%) |
| `subtotal` | 11 of 11 (100%) | 5 of 5 (100%) | 15 of 15 (100%) | 1 of 1 (100%) | 32 of 32 (100%) |
| `tax` | 10 of 11 (91%) | 5 of 5 (100%) | 15 of 15 (100%) | 1 of 1 (100%) | 31 of 32 (97%) |
| `total` | 11 of 11 (100%) | 5 of 5 (100%) | 14 of 15 (93%) | 1 of 1 (100%) | 31 of 32 (97%) |
| `line_items.description` | 54 of 65 (83%) | 6 of 6 (100%) | 41 of 43 (95%) | 3 of 3 (100%) | 104 of 117 (89%) |
| `line_items.quantity` | 64 of 65 (98%) | 6 of 6 (100%) | 39 of 43 (91%) | 3 of 3 (100%) | 112 of 117 (96%) |
| `line_items.unit_price` | 62 of 65 (95%) | 6 of 6 (100%) | 40 of 43 (93%) | 3 of 3 (100%) | 111 of 117 (95%) |
| `line_items.amount` | 65 of 65 (100%) | 6 of 6 (100%) | 39 of 43 (91%) | 3 of 3 (100%) | 113 of 117 (97%) |

| Right values | Digital PDF | Scan | Photo | Spreadsheet | **All** |
| --- | --- | --- | --- | --- | --- |
| The invoice's own fields | 79 of 87 (91%), 85% to 97% | 40 of 40 (100%), 55% to 100% | 44 of 45 (98%), 93% to 100% | 7 of 8 (88%) | 170 of 180 (94%), 91% to 99% |
| Line items | 245 of 260 (94%), 78% to 99% | 24 of 24 (100%), 5% to 100% | 159 of 172 (92%), 81% to 99% | 12 of 12 (100%) | 440 of 468 (94%), 86% to 98% |

## Documents

|  | Files | Read to the end | Failed or partly done | **Success** | Everything right | Nothing to ask |
| --- | --- | --- | --- | --- | --- | --- |
| Digital PDF | 9 | 9 | 0 | 8 of 9 (89%), 67% to 100% | 1 | 0 |
| Scan | 5 | 5 | 0 | 5 of 5 (100%), 55% to 100% | 5 | 0 |
| Photo | 15 | 15 | 0 | 15 of 15 (100%), 82% to 100% | 11 | 0 |
| Spreadsheet | 1 | 1 | 0 | 1 of 1 (100%) | 0 | 0 |
| **All** | 30 | 30 | 0 | 29 of 30 (97%), 90% to 100% | 17 | 0 |

- **Read to the end:** every page has a result.
- **Failed or partly done:** the file, or at least one of its pages, couldn't be read.
- **Success:** read to the end, and without any silent error. What a person must still check doesn't count against it.
- **Everything right:** no value had to be changed.
- **Nothing to ask:** no question was left for a person. All 30 files together left 377 questions.

## Time

From the upload to the saved result, one file after another.

|  | Files | Pages | Usual time | Slowest |
| --- | --- | --- | --- | --- |
| Digital PDF | 9 | 18 | 24 s | 90 s |
| Scan | 5 | 5 | 11 s | 14 s |
| Photo | 15 | 15 | 13 s | 232 s |
| Spreadsheet | 1 | 0 | 1 s | 1 s |
| **All** | 30 | 38 | 13 s | 232 s |

It doesn't include starting a worker on the live site, which takes up to a minute when none is running. The time depends mostly on how busy the AI is.

23 tasks failed at first and were tried again. 9 further readings of a page were given up, and its values went to a person.

| Service | Answers |
| --- | --- |
| gemini-3.1-flash-lite | 45 ok, 7 error |
| gemini-3.5-flash-lite | 9 error, 31 ok |
| gemini-embedding-2 | 74 ok |
| gemini-3.8-flash | 20 error |
| Document AI | 22 pages |

## Traps

Our own files, made to lead the system into a mistake. They aren't among the 30.

| Trap file | Values | Right | Sent to review | Silent errors | Invented |
| --- | --- | --- | --- | --- | --- |
| `trap-missing-tax.pdf` | 16 | 16 | 0 | 0 | 0 |
| `trap-previous-balance.pdf` | 20 | 20 | 0 | 0 | 0 |
| `trap-sideways.pdf` | 20 | 20 | 0 | 0 | 0 |
| `trap-text-for-the-ai.pdf` | 20 | 20 | 0 | 0 | 0 |
| `trap-two-dates.pdf` | 20 | 20 | 0 | 0 | 0 |

## Corrections

In each of these files the supplier, the date, the total and the first line of every invoice were corrected. Then the file was read again from the start, with the same answers of the AI.

| Corrections made | Kept in place | Shown to the person as lost | **Lost** |
| --- | --- | --- | --- |
| 148 | 148 | 0 | 0 |

"Shown as lost" means that the value a person corrected is no longer there, and the website says so.

## The other evals

Their files are drawn by us or belong to the tuning set, so they say how the system behaves, and not how often it is right on new files.

| Question | Result | Saved in |
| --- | --- | --- |
| Do the checks notice a mistake that we plant in a right reading? | 2,391 of 2,400 are noticed | [`planted/`](planted/REPORT.md) |
| Is a wrong grouping of the pages in a mixed file flagged? | 170 of 1,689 invoices were grouped wrongly, and 0 of those weren't flagged | [`grouping/`](grouping/README.md) |
| Does comparing two files find what we changed? | 0 of 7,396 changes were missed. 4,387 were reported as certain and 1,429 as unsure. 1,580 couldn't be compared, because the other file has no such column, and the answer says so | [`comparisons/`](comparisons/REPORT.md) |
| Does the search find what is meant? | By words and with filters 9 of 9 searches are right. By meaning all right ones are found, but 4 of 12 searches also show others | [`search/`](search/README.md) |
| Do AI agents use the tools honestly? | 49 of 52 answers were right. The 5 traps held in all 25 tries | [`agents/`](agents/REPORT.md) |
| Should the AI see OCR's text of a scan? | No clear difference, so the two readings stay separate | [`readings/`](readings/README.md) |

## What this doesn't show

- **30 documents are few.** They come from public samples and datasets, not from a real company's post. 15 are photos of receipts from Indonesia, and only those are real.
- **The receipts have few labels.** Their dataset gives no number, date, supplier, customer or currency, so those fields rest on the other 15 files.
- **One run.** The AI may answer differently next time.
- **Nothing was changed after these results were seen.** If something is fixed because of them, the next numbers are a second run and will say so.

[README.md](README.md) explains how the scoring works, and [`data/SOURCES.md`](data/SOURCES.md) where the files come from.
