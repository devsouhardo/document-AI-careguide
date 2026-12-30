# The final evaluation

30 documents that the system had never seen, read once by the whole system with live AI on {date}, at commit `{commit}`. Every number about them comes from [`{run}`](runs/{run}), and `make report` writes this page from it.

## In short

{short}
- **It asks far too often to save much work on files like these.** It would rather ask than be wrong, and that is what these numbers show: few silent errors, many questions.
- **The checks ask less since that run.** On the 12 public tuning files, which we may study, 41 of 179 values now go to a person instead of 112, and none is wrong without a question. The unseen files haven't been read again, so the numbers here are from before.
- **Amounts on the photos are the weakest part.** All of them that weren't right were flagged. The AI had copied text for them, and our own code didn't take it as an amount. The likely reason is [a rule](../docs/extraction.md#what-is-refused): `25.000` can be 25 or 25,000, so it stays unclear until other numbers on the receipt show which. Nobody looked at these files to confirm that.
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
