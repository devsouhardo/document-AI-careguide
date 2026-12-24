# Documents, progress and results

The website, agents and other systems all ask the same three questions. The live list of every endpoint, with a form to try each one, is at `/docs` on the API.

| Question | Endpoint |
| --- | --- |
| Which files are there? | `GET /documents`, newest first |
| How far is this one? | `GET /documents/{id}/status` |
| What was read? | `GET /documents/{id}/results` |

All need a [token](auth.md), and someone else's file is `404`.

## The list

`limit` is at most 100. When `next` isn't null, send it as `before` for older files. A file whose upload never finished isn't listed. `kept_until` says how long each file is kept, and `kept_days` how many days that is.

`invoices` says how many invoices were found. It is null until the whole file has been read.

`to_review` counts the questions a person should still answer: every value that is `needs_review`, every invoice with a failed check about the invoice as a whole, and every correction that no longer fits. A possible duplicate is shown with the result, but isn't counted. **While a file is being read, only those corrections count**: [no value is asked about](#results) until then. Values in the lines of one invoice that lack nothing but a [column heading](extraction.md#lines-without-column-headings) count as one question together. So do suppliers of one file that lack nothing but a confirmation and have [exactly the same name](corrections.md#the-same-supplier-on-several-invoices).

`reading` says how far a file is while it is being read, and is null otherwise. `pages_finished` counts pages that were read or failed. `seconds_left` is an estimate from the pace of this file's own pages, and null until there is something to go by. It is no promise: a busy AI makes it longer.

## Status

The document, and one entry for each page:

| `state` | Meaning |
| --- | --- |
| `waiting` | Nothing has happened yet |
| `reading` | Being read now, or between two steps |
| `done` | Read. Its values are in the results |
| `failed` | It couldn't be read, and `detail` says why |

`outcome` says [what became of the page](extraction.md#is-anything-missing). It is null until the whole file has been put together. A spreadsheet has no pages.

`attempts` counts how often a page, or the whole file, failed for the reason that is shown.

## Results

Each invoice is in the [result format](result-format.md), with an `id`. **Every value carries its own `status`. Only a `confirmed` one may be taken as fact.**

While a file is still being read, `complete` is false and the results hold the pages that are finished. Each of those pages has invoices of its own, which may still be joined with those of other pages.

**No value is asked about until the whole file has been read.** Joining pages settles some values and opens others, a page read later can join any two parts, and the pages with doubts get a [second reading](extraction.md#reading-a-page-again) only after the last page. So no doubt about a finished page is certain before the end. The same goes for a file that is paused until tomorrow, and for one that is being read again with its old result in view.

`limit` is at most 100 invoices. When `next` isn't null, send it as `skip`.

An invoice's `id` changes whenever its file is read or put together again. Its `revision` goes up with every [correction](corrections.md).

`lost_corrections` lists decisions about values that are gone since the file was read again.

## Reading a file again

`POST /documents/{id}/reprocess` with `{"what": "failed"}` reads only what failed, and `{"what": "all"}` everything from the start. While the file is being read it does nothing, so pressing twice starts one job.

- **Retrying touches no other page.** Only the failed tasks run again, then the file is put together from all pages. A second reading is only considered for the pages that were just read.
- **Saved answers from the AI and OCR are used again**, so reading everything costs nothing unless the prompt has changed. `"fresh": true` asks again. An earlier answer stays in use until the fresh one arrives, so a limit or a failure in the middle loses nothing. If a fresh reading of a page fails, the page is marked as failed and shows its earlier values.
- **The result stays in view** until the new one is complete. The one before is kept in `earlier_results`, and every AI answer in `ai_calls`.
- **[Corrections](corrections.md) are put back** into the new result.

A file that was refused when it arrived wasn't kept, so the answer is `409` and `can_read_again` is false.

## Deleting a file

`DELETE /documents/{id}` deletes a file for good, also while it is being read, with every comparison it is in. Without it, the same happens 7 days after the upload. [security.md](security.md#deleting) says what goes and when.

## On the website

The first page lists the files, and `/documents?id=…` shows one. The website is static files, so the id is in the query.

- [`usePolled`](../web/src/lib/use-polled.ts) asks every 2 seconds while a file is being read, every 30 minutes while it is paused, and not at all when there is nothing to wait for. Everything shown comes from the API, so a reload or a closed tab loses nothing.
- The first page is one list: what is being read, then what has questions, then the rest, each newest first. A file with questions has a button that opens them.
- "Upload" opens a dialog with the file types, two samples and the warning about private documents. A file that is dropped on the page opens it too, and nothing is sent before "Upload" is pressed there. Without any files, the same is on the page itself.
- The search is above the files, and its results take their place until it is cleared. The filters appear with it. What is searched for is in the address. Old links to `/search` lead there.
- A file can be opened at any time. While it is being read, its page shows the step it is at, how many pages are finished and about how long the rest takes, with the finished results below. In the list, the file has a bar with the same. When nobody can say how far it is, the bar moves without claiming a share.
- An address can name one value, as `invoice`, `field` and `line`. The file then opens at its page with the value marked. Otherwise, the first value that waits for a person is marked, or the total. "Check this invoice" leads to its first question, and "Back to the file" from there to the same invoice. `from` has the search that somebody came from, and then the way back leads there.
- When the connection drops, the last known state stays, with a note that it is reconnecting. It tries again after 1 second, then more slowly up to 30, and at once when the browser says it is back. The results are fetched the same way.
- Finished pages are shown while others are being read. Questions, and joining and splitting pages, wait until the whole file has been read, and the page says so.
