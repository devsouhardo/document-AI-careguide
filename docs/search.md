# Search

`POST /search` finds invoices by words, by meaning and with filters. On the website the search is part of the [files](documents.md#on-the-website). Both use [`find(owner, search)`](../api/app/search/find.py), which [agents](mcp.md) use too.

| Part | Finds |
| --- | --- |
| `q` | Words in the supplier, customer, invoice number, line descriptions and file name, and invoices that are about the same thing |
| `supplier` | Part of the supplier's name |
| `date_from`, `date_to` | The invoice date, both inclusive |
| `amount_min`, `amount_max` | The total, both inclusive, as exact decimals. Use `currency` too, because amounts aren't converted |
| `currency` | Three letters |
| `status` | `needs_review` when anything on the invoice is left to check or its file is still being read, `confirmed` for the others |

All are optional, and all that are given must fit. Without `q`, the newest invoices come first. `limit` is at most 50. When `next` isn't null, send it as `skip`.

An empty value passes no filter on it, because empty isn't zero. So an invoice whose total couldn't be read is missing from a search by amount until someone adds the total.

## What a result says

- **Why it is one**, in `matches`: the field with the words and its text, or `meaning`. `words_missing` names the words it doesn't have.
- **The status and place of every value**, and why it isn't confirmed. The website says "To check" once for each invoice, also when only a line of it is meant. The page of the file underlines which values are meant.
- **What is printed**, in `printed`. The website shows an amount with as many zeros at its end as the document does, so 327.6 is shown as 327.60.
- **Where to open it**, in `spot`: the page or cell of the value that matched. The website opens the file there, with the value marked. "Check this invoice" leads on to its [questions](review.md), and "Search results" back to the search.

## By words

Postgres full-text search with the `simple` rules, so names and numbers stay as written, in any language. From four letters on, the start of a word is enough. In invoice numbers and file names, any three characters in a row are enough, so `1042` finds `NW-1042`.

An invoice with every word comes before one with some. Invoices with fewer words are only shown when none has more. Every match can be reached with `next`, however many there are.

One search looks for 12 words. `words_skipped` names any after that, and the website shows them. The search by meaning uses the whole text.

Only the values are searched, not the full text of the pages. The page still says what it said before a correction, so searching it would find a corrected invoice under its old text. It also means that every match has a status.

## By meaning

Each invoice has one vector, made by `gemini-embedding-2` from its supplier, customer and line descriptions. The search text gets one too, and the closest ones are results. Two limits keep noise out: a result must be alike enough, and almost as alike as the best one. At most the 20 closest are added to those found by words. [`evals/search/`](../evals/search/README.md) shows how well this works.

The two lists are joined by rank: a result scores `1 / (60 + its place)` in each list it is in. An invoice is in the list of words only if it has every word, or the exact number: `1042` or `NW-1042` for NW-1042. One with only some of the words comes after all matches by meaning, because one word says less than the meaning of all of them. A search for a number only, such as `NW-1042`, has no meaning to compare and asks no AI.

**When the AI isn't available** (no key, a limit, an error, or no answer in 3 seconds), the results match the words only. `meaning.state` is then `unavailable` and `why` says why. The website shows both. `not_ready` counts invoices that have no vector yet.

## Keeping it up to date

The search by words reads the tables themselves, so a corrected value is found by its new text, and not by its old one, as soon as it is saved.

The vectors are made by the background task `embed_invoices`, see [`index.py`](../api/app/search/index.py):

- It is added whenever a result is saved, and when a person changes a supplier, customer or description. Accepting one changes no text, so nothing is made again. The old vector is removed in the same transaction as the change, so the old meaning stops matching at once too.
- **It isn't part of reading a file.** The file is `done` without it. When it waits or fails, the file isn't paused, failed or partly done.
- It waits until no other task can be claimed, so older files without vectors never hold up a new upload.
- A task that is running while a text changes is done again.
- The answers are kept in `ai_calls`, so reading a file again asks only about texts that are new.
- Files without vectors, such as those from before the search, are picked up when a worker starts. One that failed is tried again after a day.
- Deleting a document deletes its vectors and the saved answers.

## Limits

Google doesn't publish the free limits of this model, only in the account itself. The app allows 100 requests a minute and 1,000 a day for invoices and searches together, [counted like all others](jobs.md#staying-inside-the-free-limits). One person can make 200 searches by meaning in a day, so that they can't use up everyone's. A search that was sent counts even if no answer came in time. One that our own limits stopped doesn't. Both are in [`settings.py`](../api/app/settings.py). The last 200 searches are remembered by each API process, so more results or another filter cost nothing.

## What the logs keep

The search is a `POST`, so what someone searches for isn't part of the address and no request log has it. [security.md](security.md#logs) has the rest.
