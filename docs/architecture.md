# Architecture

How the parts fit together, why they were chosen, what was tested, and what happens beyond the free tier. The other pages explain [each part](README.md) on its own.

## The parts

```mermaid
flowchart LR
    person([Person]) --> site
    agent([AI agent]) -- "access key" --> api
    site["Website<br>Next.js as static files<br>Cloudflare Workers"] -- "session token" --> api
    site -- "signs in" --> clerk[Clerk]
    site -- "file, with a signed link" --> bucket
    api["API<br>FastAPI on Cloud Run"] --> db
    api -- "signs links" --> bucket
    api -- "starts" --> worker
    api -- "search by meaning" --> gemini
    daily["Cloud Scheduler<br>once a day"] -- "starts" --> worker
    worker["Worker<br>Cloud Run job"] -- "tasks and results" --> db
    worker -- "files, pictures, words" --> bucket
    worker -- "scans and photos" --> ocr["Document AI<br>OCR"]
    worker -- "one page at a time" --> gemini["Gemini"]
    db[("Postgres on Neon<br>values, tasks, limits,<br>search, vectors")]
    bucket[("Private bucket<br>Google Cloud Storage")]
```

The API and the worker are one Docker image. On your machine, Docker runs Postgres and a stand-in for the bucket, and the worker is a process. The [demo](demo.md) needs neither Clerk nor Google there.

## What happens to a file

Each box is a task in the `jobs` table, with the name it has there, and [a test](../api/tests/test_docs.py) compares the names with the worker's code. [jobs.md](jobs.md) explains how a task is taken, saved and tried again.

```mermaid
flowchart TD
    upload([Upload]) --> open_file
    open_file -- "PDF or picture: each page" --> read_page
    open_file -- "spreadsheet" --> read_sheets
    read_page -- "has its own text, or OCR gave it" --> extract_page
    extract_page -. "the AI sees an amount that the text lacks" .-> scan_page
    scan_page --> extract_page
    extract_page -- "after the last page" --> check_result
    check_result -. "a check failed" .-> reread_page
    reread_page --> check_again
    check_again -. "the readings disagree" .-> reread_hard_page
    check_result --> build_result
    check_again --> build_result
    reread_hard_page --> build_result
    build_result --> review([A person answers what is left])
    read_sheets --> review
    build_result --> embed_invoices
    read_sheets --> embed_invoices
    review -- "a changed text" --> embed_invoices
```

- **The AI only copies.** It returns the text as printed and has no field for a calculated value. Our own code turns it into dates and numbers, finds it on the page and refuses what isn't there. See [extraction.md](extraction.md).
- **A value is confirmed by the page, never by the AI's word.** Labels, sums, positions and a second reading are checked. A check that couldn't run is `not_checked` and counts as no proof. See [result-format.md](result-format.md).
- **What isn't confirmed goes to a person**, with its place on the page and the reason. See [review.md](review.md).

## The database

[database.md](database.md) lists every table and has the full diagram. It is drawn from the real schema, and a test fails when it is out of date (`test_the_documented_diagram_matches_the_migrations` in [`test_database.py`](../api/tests/test_database.py)).

## Why it is built this way

| Choice | Instead of | Why | What it costs |
| --- | --- | --- | --- |
| Tasks in a Postgres table | Redis with a queue library | A result and its task's `done` are saved in one transaction, so a crash can't keep one without the other. [Crash tests](jobs.md#what-a-stop-can-cost) stop the worker at every point to prove it. It is also one service less to run and pay for | Taking a task is a database query. That is nothing beside the seconds an AI answer takes |
| Limits counted in Postgres | Redis counters | All workers share them, and they survive a restart. See [jobs.md](jobs.md#staying-inside-the-free-limits) | One short transaction for each AI request |
| Vectors in Postgres (pgvector) | A separate vector database | A correction removes the old vector in the same transaction, and one query holds the filters, the owner and the meaning. See [search.md](search.md) | Vectors share the database's memory and storage |
| One worker that starts on upload and exits | A worker that always runs | Nothing runs, or keeps the database awake, while there is no work | The first page waits until the job has started |
| Files go straight to the bucket | Files through the API | The API needs no memory for them, and they can't fill it. See [uploads.md](uploads.md) | The stored file must be checked afterwards |
| One page in each AI request | The whole file at once | A failure costs one page, every value has a page, and a long file needs no longer answer | Our own code must [join pages into invoices](extraction.md#which-pages-make-one-invoice) |
| OCR and AI read a scan separately | The AI sees OCR's text | If both read the same, that proves something. [Measured here](../evals/readings/README.md) | Two services for each scan |
| Digital pages skip OCR | OCR for every page | Their own text is exact and free | Each page must be [judged first](files.md#digital-text-or-ocr) |
| A static website | A server for pages | It has no secrets and no server to pay for | The browser loads everything from the API |
| Exact decimals from the page to the screen | Floats | 0.10 stays 0.10. `test_money_comes_back_digit_for_digit` in [`test_database.py`](../api/tests/test_database.py) | JSON carries amounts as text |

## What was tested

Tests run on every push, and a deployment waits for them. Measurements are run by hand and saved, and a test fails when a report and the numbers saved for it differ.

| Question | Answer | Where |
| --- | --- | --- |
| How well does it read documents it has never seen? | 30 files, read once: 83% of the values right, 1 silent error, and 88% sent to a person | [`evals/report.md`](../evals/report.md) |
| Do the checks notice a wrong value? | 2,291 of 2,291 planted mistakes were noticed | [`evals/planted/`](../evals/planted/REPORT.md) |
| Are the pages of a mixed file joined correctly? | 170 of 1,689 invoices in mixed files were grouped wrongly, and every one was flagged | [`evals/grouping/`](../evals/grouping/README.md) |
| Does a comparison find every difference? | 0 of 7,396 planted differences were missed | [`evals/comparisons/`](../evals/comparisons/REPORT.md) |
| Does the search find what a person means? | All right ones are found in 21 known searches. Some searches by meaning show others too | [`evals/search/`](../evals/search/README.md) |
| Does an AI agent use the tools correctly, and resist traps? | 49 of 52 answers were right, and the 5 traps held every time | [`evals/agents/`](../evals/agents/REPORT.md) |
| Does it hold up with 1,000 pages? | Every page has an outcome after 72 minutes, with a stand-in for Gemini and a worker killed on the way. The worker held at most 256 MB | [`evals/large/`](../evals/large/REPORT.md) |
| Does a crash lose or double anything? | The worker is stopped at every point of every step | [`api/tests/crash/`](../api/tests/crash/) |
| Can people see each other's files? | Every endpoint is called as a stranger | [security.md](security.md) |
| Do the pages work, also by keyboard, on a phone and in the dark? | The main paths in a real browser | [browser-tests.md](browser-tests.md) |
| Does the live site still read a new scan? | One new scan after every deployment | [deploy.md](deploy.md#the-check-after-each-deployment) |

## What wasn't tested

- **Accuracy in very long files.** The 1,000 pages were read by a stand-in that knows the answers. 1,000 scanned pages were never tried.
- **Many people at once.** The live site has not been put under load.
- **Languages other than English**, beyond a few files. The [labels](extraction.md#does-the-label-fit) that confirm a value are English, so more values of other files go to a person.
- **Handwriting.** No labelled file was chosen for it. See the [labelled files](../evals/data/SOURCES.md).
- **Real private invoices.** All files are public samples or made up. On the free tier, Google may use what is sent to it, so [nothing private should be uploaded](security.md#what-is-not-protected).
- **An outside security review.** [security.md](security.md#what-is-not-protected) lists what isn't protected.

## Beyond the free tier

What stops first, in this order, and what to change. Only the left column was measured or is a limit that is set today. The changes on the right have not been tried.

| What stops it today | What to change |
| --- | --- |
| **500 AI requests a day** for the first reading, for everybody together, and 15 a minute. A page takes one or more. In the [run with 1,000 pages](../evals/large/REPORT.md#time), nearly all of the 72 minutes went to that limit | A Gemini key with billing, then higher `ai_limits` in [`settings.py`](../api/app/settings.py). Google then also [stops using the documents](https://ai.google.dev/gemini-api/terms) to improve its products |
| **900 scanned pages a month** | Raise `ocr_pages_a_month`. Document AI has no spend cap, so this number is the only brake |
| **1 GB of database** | A paid Neon plan. Files are deleted after 7 days, so the size follows the uploads of a week. [1,000 pages took 57 MB](../evals/large/REPORT.md#database-and-storage) |
| **4 tasks at once in a worker**, which is enough for 15 requests a minute | Raise `tasks_at_once`, or start more workers. They already share the queue safely (`test_workers_together_never_take_the_same_task` in [`test_worker.py`](../api/tests/test_worker.py)). More memory would let one worker do several of the [large steps](jobs.md#several-tasks-at-once) at once |
| **2 instances of the API** | Raise it in [`deploy.yml`](../.github/workflows/deploy.yml). The limit of requests a minute is counted in each instance, so with many of them it belongs in the database or in front of the API |
| **100 accounts** in Clerk's development mode | A domain of our own and a production app in Clerk. See [auth.md](auth.md#the-live-site-uses-clerks-development-mode) |

The queue in Postgres stays the right choice until taking tasks, and not the AI, is what a file waits for. Each page needs a few tasks and seconds of AI time, so that is far away. Then a queue service could replace the `jobs` table, and saving a result and finishing its task would need another way to stay together.
