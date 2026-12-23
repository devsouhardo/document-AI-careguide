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

A scanned page has no digital text, so its `text` is empty. Reading those comes with #21, and spotting text that can't be trusted with #22.
