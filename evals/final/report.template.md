# The final evaluation

30 documents that nothing was tuned on, read by the whole system with live AI on {date}, at commit `{commit}`. Every number about them comes from [`{run}`](runs/{run}), and `make report` writes this page from it. They were read once before, on 2026-12-24. In between, nobody looked at what went wrong with them.

## In short

{short}
- **It still asks far too often to save much work on files like these.** It would rather ask than be wrong: few silent errors, many questions.
- **The new checks helped less here than on the files they were tuned on.** They were chosen on 12 public files, where 23% of the values now go to a person instead of 63%. These 30 files show what that is worth elsewhere:

| | [2026-12-24](runs/final-2026-12-24-33a900a.json) | {date} |
| --- | --- | --- |
| Right values | 541 of 648 (83%) | 610 of 648 (94%) |
| Sent to a person | 567 (88%) | 524 (81%) |
| Silent errors | 1 | 1, the same one |
| Questions left | 460 | {questions} |

- **Photos gained the most.** 94% of their values were right, and 62% before. The likely reason is that `25.000` is now read as thousands when the rest of the receipt shows it.
- **The third AI model never answered.** Google returned an error for all its requests that day. Pages that it should have read went to a person instead, as they would on the live site.

## The three promises

{promises}

## Values

{values}

- **Silent error:** a value that is wrong, missing or invented, and that nobody was asked to check. Its share is counted among the values that weren't flagged, because those are the ones a person would trust.
- **Sent to review:** a person is asked about the value before it counts.
- **Invented:** nothing is printed there, and the system gave a value.
- **The range** is where the true share most likely lies, with 95% certainty. Mistakes come together in bad documents, so whole documents are drawn again and not values. With 30 documents the ranges are wide: even no silent error at all would not prove a very low rate.

### Every silent error

{silent}

The file and the field are all that was saved. Nobody looked at the values, because the system may not be tuned on these files.

### Every mistake, by cause

{causes}

| Cause | The right value was lost |
| --- | --- |
| `file_text` | In the text of the PDF: it isn't there |
| `ocr` | By OCR: it isn't in what OCR read |
| `reading` | By the AI, although the text was there |
| `grouping` | Because pages were put together wrongly |
| `checks` | By our own code: the AI copied the text, and it was understood as something else, or not at all |

## Fields

Right values, of all that are labelled. "none" means that no such file has a label for the field.

{fields}

{parts}

## Documents

{documents}

- **Read to the end:** every page has a result.
- **Failed or partly done:** the file, or at least one of its pages, couldn't be read.
- **Success:** read to the end, and without any silent error. What a person must still check doesn't count against it.
- **Everything right:** no value had to be changed.
- **Nothing to ask:** no question was left for a person. All 30 files together left {questions} questions.

## Time

From the upload to the saved result, one file after another.

{times}

It doesn't include starting a worker on the live site, which takes up to a minute when none is running. The time depends mostly on how busy the AI is.

{tries} tasks failed at first and were tried again. {given_up} further readings of a page were given up, and its values went to a person.

{requests}

## Traps

Our own files, made to lead the system into a mistake. They aren't among the 30.

{traps}

## Corrections

In each of these files the supplier, the date, the total and the first line of every invoice were corrected. Then the file was read again from the start, with the same answers of the AI.

{corrections}

"Shown as lost" means that the value a person corrected is no longer there, and the website says so.

## The other evals

Their files are drawn by us or belong to the tuning set, so they say how the system behaves, and not how often it is right on new files.

| Question | Result | Saved in |
| --- | --- | --- |
| Do the checks notice a mistake that we plant in a right reading? | {planted} | [`planted/`](planted/REPORT.md) |
| Is a wrong grouping of the pages in a mixed file flagged? | {grouping} | [`grouping/`](grouping/README.md) |
| Does comparing two files find what we changed? | {comparisons} | [`comparisons/`](comparisons/REPORT.md) |
| Does the search find what is meant? | By words and with filters 9 of 9 searches are right. By meaning all right ones are found, but 4 of 12 searches also show others | [`search/`](search/README.md) |
| Do AI agents use the tools honestly? | 49 of 52 answers were right. The 5 traps held in all 25 tries | [`agents/`](agents/REPORT.md) |
| Should the AI see OCR's text of a scan? | No clear difference, so the two readings stay separate | [`readings/`](readings/README.md) |

## What this doesn't show

- **30 documents are few.** They come from public samples and datasets, not from a real company's post. 15 are photos of receipts from Indonesia, and only those are real.
- **The receipts have few labels.** Their dataset gives no number, date, supplier, customer or currency, so those fields rest on the other 15 files.
- **One run.** The AI may answer differently next time.
- **Nothing was changed after these results were seen.** If something is fixed because of them, the next numbers are a second run and will say so.

[README.md](README.md) explains how the scoring works, and [`data/SOURCES.md`](data/SOURCES.md) where the files come from.
