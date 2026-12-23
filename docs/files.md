# Reading files

An uploaded file becomes pages. Each page gives three things, whichever way it was read:

| What | Where it is kept |
| --- | --- |
| Text, one line for each printed line, in the order the file draws them | `pages.text` in Postgres |
| Every word and its box | `documents/{id}/pages/{n}.words.json` in the bucket |
| A picture of the page (WebP) | `documents/{id}/pages/{n}.webp` in the bucket |

Boxes are fractions of the page as displayed, from its top left corner, as in the [result format](result-format.md).

Two steps do it: `open_file` counts the pages and queues `read_page` for each. What the pages say is then read by [extraction](extraction.md). See [jobs.md](jobs.md).

A spreadsheet has no pages. See [Spreadsheets](#spreadsheets).

## Files that can't be read

[`app/files/inspect.py`](../api/app/files/inspect.py) looks at a file before anything is read from it. What it finds is final, so it isn't tried again.

| Problem | What the person sees |
| --- | --- |
| Empty | "This file is empty" |
| Locked | "This file is locked with a password" |
| Damaged | "This file is damaged" |
| Something else than its name says | "This file isn't really an Excel file" |
| Too large | The limit it passed: 1,000 pages, 75 million dots in a picture, or a [spreadsheet's limits](#spreadsheets) |

A few of these are already found when the [upload](uploads.md) finishes.

**Files are opened in a second process** ([`app/files/apart.py`](../api/app/files/apart.py)), because a bad file can hang or crash the library that reads it. It gets 90 seconds and 600 MB. When it takes too long it is killed, and when it crashes only it is gone. The worker carries on with a new one, and the file fails after its [usual tries](jobs.md).

## Digital PDFs

[`app/files/pdf.py`](../api/app/files/pdf.py) uses PDFium, the PDF engine in Chrome.

- **One page at a time.** The file is opened from disk, one page is read, and everything is closed again, so 1,000 pages need no more memory than one.
- **Rotation and cropping.** PDFium itself maps each letter to its displayed place, so a rotated page needs no special case.
- **What isn't visible isn't read.** Text outside the cropped page is dropped.
- **Huge pages are safe.** The picture is at most 2,200 pixels on its longest side, whatever size the page claims.
- **Limits.** A file can have at most 1,000 pages.

Text that nobody can see, such as an old reading behind a scan, is dropped.

## Digital text or OCR

[`app/files/route.py`](../api/app/files/route.py) decides for each page, and keeps the reason in `pages.source_reason`. OCR reads a page when:

| Sign | How it is measured |
| --- | --- |
| It has no text | No visible word |
| Its text is garbled | More than 5% of its letters stand for nothing |
| A picture covers it | Pictures take up more than half of the page. Text behind a scan is somebody's earlier reading |
| Its text is only part of it, such as a footer | More than 75% of the ink isn't under any word. Digital pages in our files have at most 53% |
| The AI sees something else | It copied an amount from the picture that the page's own text doesn't have |

The last one is only known after the AI has answered. The page then goes through `scan_page`, and the AI is asked again with the new text. If OCR isn't available, the page keeps its own text, and the amount stays refused.

## Scans and photos

JPG, PNG and TIFF files, with one or more pages, are opened by [`app/files/pictures.py`](../api/app/files/pictures.py). They and scanned PDF pages are then read by Google Document AI in [`app/files/ocr.py`](../api/app/files/ocr.py), which gives text and places in the same shape as a digital page, plus:

- how sure it is of each word, from 0 to 1;
- how good the picture is, from 0 to 1, in `pages.quality`.

Good to know:

- **The right way up.** A photo is turned as its camera noted. If a page is still tilted or sideways, Google sends back a straightened picture, and that one is kept, because the places fit it and not the picture we sent.
- **Never sent twice.** A result is saved in the bucket at once and found again by a fingerprint of the picture, for the same person only. An empty page isn't sent at all.
- **900 pages a month.** A place is taken in `usage_counts` before a page is sent, so workers running together can't pass the limit. At the limit, a page fails with that reason, and nothing is sent.
- **When the service is down,** the page is tried again as in [jobs.md](jobs.md), then fails alone.

The service was chosen after a test on 12 hard pages: see #20. To use it on your machine, sign in with `gcloud auth application-default login` and set `OCR_PROCESSOR`. The tests use replies saved in [`api/tests/replies/`](../api/tests/replies/) and never call it.

## Spreadsheets

XLSX, XLS and CSV files are read in one step, `read_sheets`. [`app/files/sheets.py`](../api/app/files/sheets.py) opens them as plain grids of cells, and [`app/extraction/tables.py`](../api/app/extraction/tables.py) turns those into invoices. Every value points at its cell.

- **Headings decide.** The words in [`app/checks/labels.py`](../api/app/checks/labels.py) say which column holds what. Only when an important column is missing and a heading is unknown is the AI asked, and it sees the headings and three rows, not the file.
- **Three layouts work:** one invoice in each row, one line in each row (with the invoice's number, on the same or another sheet), and a sheet laid out like a printed invoice.
- **Numbers keep every digit.** `00123` stays `00123`, whether it is text or a number shown in five digits. Dates are right in both of Excel's date systems.
- **A totals row is not an invoice.** Its numbers are compared with the rows above it. When they match, the column is confirmed. When they don't, every value in it is flagged.
- **`03/04/2026` and `1.234`** take the meaning that the other values of the sheet show. When nothing shows it, they stay `unclear`.
- **Formulas aren't recalculated and macros never run.** The result saved by Excel is used. A formula without one is empty and flagged.
- **Nothing is left out silently.** `GET /documents/{id}/sheets` lists every sheet, whether it was used, hidden or skipped, and every row that wasn't used, with the reason. Hidden sheets and rows aren't read.
- **Limits:** 20,000 rows, 400,000 cells, and 80 MB once unpacked.
