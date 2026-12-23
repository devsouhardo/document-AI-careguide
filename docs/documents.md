# Documents, progress and results

The website, agents and other systems all ask the same three questions. The live list of every endpoint, with a form to try each one, is at `/docs` on the API.

| Question | Endpoint |
| --- | --- |
| Which files are there? | `GET /documents`, newest first |
| How far is this one? | `GET /documents/{id}/status` |
| What was read? | `GET /documents/{id}/results` |

All need a [token](auth.md), and someone else's file is `404`.

## The list

`limit` is at most 100. When `next` isn't null, send it as `before` for older files. A file whose upload never finished isn't listed.

`to_review` counts what a person should still check: every value that is `needs_review`, every invoice with a failed check about the invoice as a whole, and every correction that no longer fits. A possible duplicate is shown with the result, but isn't counted.

## Status

The document, and one entry for each page:

| `state` | Meaning |
| --- | --- |
| `waiting` | Nothing has happened yet |
| `reading` | Being read now, or between two steps |
| `done` | Read. Its values are in the results |
| `failed` | It couldn't be read, and `detail` says why |

`outcome` says [what became of the page](extraction.md#is-anything-missing). It is null until the whole file has been put together. A spreadsheet has no pages.

## Results

Each invoice is in the [result format](result-format.md), with an `id`. **Every value carries its own `status`. Only a `confirmed` one may be taken as fact.**

While a file is still being read, `complete` is false and the results hold the pages that are finished. Each of those pages has invoices of its own, which may still be joined with those of other pages. So a value that seems to be missing isn't counted for review until the file is complete.

`limit` is at most 100 invoices. When `next` isn't null, send it as `skip`.

An invoice's `id` changes whenever its file is read or put together again. Its `revision` goes up with every [correction](corrections.md).

`lost_corrections` lists decisions about values that are gone since the file was read again.

## On the website

The first page lists the files, and `/documents?id=…` shows one. The website is static files, so the id is in the query.

- [`usePolled`](../web/src/lib/use-polled.ts) asks every 2 seconds while a file is being read, every 30 minutes while it is paused, and not at all when there is nothing to wait for. Everything shown comes from the API, so a reload or a closed tab loses nothing.
- When the connection drops, the last known state stays, with a note that it is reconnecting. It tries again after 1 second, then more slowly up to 30, and at once when the browser says it is back.
- Finished pages are shown while others are being read. Joining and splitting pages waits until the whole file has been read.
