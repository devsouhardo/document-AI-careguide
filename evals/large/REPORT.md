# 1,000 pages in one file

Made by `make large` at commit `ffe865e` on 2026-12-24. [README.md](README.md) says what is real here and what isn't.

**This tests the processing, not the accuracy.** The AI was a stand-in that knows the answers, and all pages have their own text. Nothing here says how well 1,000 pages, or 1,000 scans, would be read.

## The file

|  |  |
| --- | --- |
| Pages | 1000 |
| Pages without an outcome | 0 |
| Outcomes | 999 used, 1 failed |
| What the person is told | Partly done. Page 500 could not be read |
| Invoices and lines | 999 and 3019 |
| Questions for a person | 34 |
| Totals that the stand-in misread | 20, of which 0 were confirmed |

## Time

Minutes after the upload began. One worker does several things at once, so the stages overlap.

| When | Minutes |
| --- | --- |
| Every page has its text and picture | 10.5 |
| The AI has read every page | 70.5 |
| The doubtful pages are chosen | 70.9 |
| They are read again by the second model | 71.1 |
| It is known what is still doubtful | 71.5 |
| **The file is done**, grouped, checked and saved | 71.9 |
| The search by meaning knows it too | 80.2 |

## Workers

| Worker | Minutes | Program, most MB | With files, most MB | How it ended |
| --- | --- | --- | --- | --- |
| 1 | 20.1 | 242 | 256 | By itself |
| 2 | 7.5 | 89 | 105 | Killed by the test |
| 3 | 20.1 | 94 | 101 | By itself |
| 4 | 20.1 | 91 | 101 | By itself |
| 5 | 11.0 | 236 | 246 | By itself |

The kill came after 27.9 minutes, with 400 pages read and 3 tasks under way. Answers that were saved and still asked for again: 0.

## Memory

The most that the worker's program held while each kind of task was running, perhaps beside others. The limit is 1,024 MB.

| Task | Most MB | Longest, seconds |
| --- | --- | --- |
| `open_file` | 137 | 1.1 |
| `read_page` | 242 | 0.6 |
| `extract_page` | 242 | 20.3 |
| `check_result` | 226 | 23.0 |
| `reread_page` | 233 | 5.4 |
| `check_again` | 236 | 23.7 |
| `build_result` | 236 | 27.1 |
| `embed_invoices` | 228 | 60.6 |

The API held at most 180 MB with its files, of 512 MB.

## Requests

| Model and answer | Requests |
| --- | --- |
| gemini-3.5-flash-lite ok | 10 |
| gemini-embedding-2 ok | 719 |
| gemini-3.1-flash-lite ok | 999 |
| gemini-3.1-flash-lite error | 33 |

30 readings failed and were tried again, and 1 page failed for good.

## Database and storage

|  | MB |
| --- | --- |
| Database, of the 1,000 that Neon has for free | 57 |
| `check_results` | 17 |
| `evidence` | 14 |
| `invoices` | 8 |
| `ai_calls` | 2 |
| `jobs` | 2 |
| `line_items` | 2 |
| `pages` | 1 |
| Storage, 2001 files | 42 |

## The website

|  | Usual, seconds | Slowest, seconds |
| --- | --- | --- |
| The progress of the file, asked while it is read | 0.13 | 0.2 |
| The list of files, asked while it is read | 0.04 | 0.11 |
| 100 invoices, asked while it is read | 0.16 | 0.29 |
| The finished file opens | 0.32 |  |
| The first question is there, with its page | 3.32 |  |
| From an answer to the next question | 2.01 | 2.11 |
