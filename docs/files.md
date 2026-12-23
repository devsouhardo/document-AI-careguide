# Reading files

An uploaded file becomes pages. Each page gives three things, whichever way it was read:

| What | Where it is kept |
| --- | --- |
| Text, one line for each printed line, in the order the file draws them | `pages.text` in Postgres |
| Every word and its box | `documents/{id}/pages/{n}.words.json` in the bucket |
| A picture of the page (WebP) | `documents/{id}/pages/{n}.webp` in the bucket |

Boxes are fractions of the page as displayed, from its top left corner, as in the [result format](result-format.md).

Two steps do it: `open_file` counts the pages and queues `read_page` for each. What the pages say is then read by [extraction](extraction.md). See [jobs.md](jobs.md).

## Digital PDFs

[`app/files/pdf.py`](../api/app/files/pdf.py) uses PDFium, the PDF engine in Chrome.

- **One page at a time.** The file is opened from disk, one page is read, and everything is closed again, so 1,000 pages need no more memory than one.
- **Rotation and cropping.** PDFium itself maps each letter to its displayed place, so a rotated page needs no special case.
- **What isn't visible isn't read.** Text outside the cropped page is dropped.
- **Huge pages are safe.** The picture is at most 2,200 pixels on its longest side, whatever size the page claims.
- **Limits.** A file can have at most 1,000 pages. A locked or damaged file fails with a plain reason and isn't retried.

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
