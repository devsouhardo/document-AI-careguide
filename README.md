<div align="center">

<img src="web/src/app/icon.svg" width="88" alt="">

# Careguide

**Reads invoices and receipts, checks each value, and asks you only about what it couldn't confirm.**

<a href="https://careguide.snuggycat.workers.dev"><img src="docs/images/live-site.svg" width="480" alt="Open the live site. The demo needs no account"></a>

**Watch the 90-second walkthrough**

https://github.com/user-attachments/assets/a9391629-2f63-43bc-8d7d-7dd53bc0fb97

[How it works](#how-it-works) · [Architecture](#architecture) · [Database](#database) · [Tests](#automated-tests) · [Evaluation](#evaluation-report) · [Run it](#run-it-yourself) · [All docs](docs/README.md)

[![CI](https://github.com/devsouhardo/document-AI-careguide/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/devsouhardo/document-AI-careguide/actions/workflows/ci.yml)

</div>

## How it works

![The AI copies the date, the total and the currency sign from a receipt. The date is proven by its label and the total by the sum of the lines. Nothing proves which currency the dollar sign means, so a person types USD. Then the values can be searched, compared and used by an AI agent](docs/images/flow.svg)

The AI only copies what is printed. Our own code looks for proof of each value, and a person is asked about the rest.

<details>
<summary>The four steps</summary>

1. **Copy.** The AI returns only the text as printed. It has no field for a calculated value.
2. **Check.** Our own code finds each value on the page and looks for proof: its label, the sums, a second reading. A check that couldn't run never counts as a pass.
3. **Ask.** What has no proof goes to a person, with its place on the page and the reason.
4. **Use.** Search the values, compare two files, or let an AI agent do both.

</details>

## Try it

Open the [live site](https://careguide.snuggycat.workers.dev) and press **Open the demo**. [The demo](docs/demo.md) is shared by everyone and starts over every day.

- Press **Answer 3 questions**. `Y` accepts, `E` lets you type the right value, and `S` skips.
- Under **Compare**, choose `supplier-invoices.pdf` and `ledger.xlsx`. One total differs.

<details>
<summary>See the screens</summary>

<table>
<tr>
<td width="50%" valign="top">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/file-dark.webp">
  <img src="docs/images/file-light.webp" alt="The invoices of a file, with the total marked on its page">
</picture>

**A file.** Each invoice beside its page. Press a value to see where it is printed.

</td>
<td width="50%" valign="top">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/compare-dark.webp">
  <img src="docs/images/compare-light.webp" alt="A comparison of a PDF with a spreadsheet, where one total is 372.60 on the invoice and 327.60 in the list">
</picture>

**Compare.** What differs between two files, such as the invoices and your own list.

</td>
</tr>
<tr>
<td width="50%" valign="top">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/search-dark.webp">
  <img src="docs/images/search-light.webp" alt="Four invoices found for the words desk lamp">
</picture>

**Search.** Find an invoice by its words, by what it is about, or with filters.

</td>
<td width="50%" valign="top">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/agents-dark.webp">
  <img src="docs/images/agents-light.webp" alt="The page that connects an AI agent, with a choice between read only and full">
</picture>

**Agents.** An AI agent can search and compare through MCP. It can never approve a value.

</td>
</tr>
</table>

</details>

## Architecture

![You upload a PDF, an image, an Excel file or a CSV on the website, which stores it in a private bucket. The API starts a worker. The worker takes the file, sends scans to Document AI and pages to Gemini, and saves the results in Postgres. The API reads the values from there for the website, and for AI agents](docs/images/architecture.svg)

Upload a PDF, an image, an Excel file or a CSV. Nothing runs while there is no work, and a crash loses no result. [More about the architecture](docs/architecture.md)

<details>
<summary>File types, and how each is read</summary>

| You can upload | Endings | How it is read |
| --- | --- | --- |
| PDF with text | `.pdf` | Its own text is exact, so it needs no OCR. Gemini copies the values |
| Scan or photo | `.pdf` `.jpg` `.jpeg` `.png` `.tif` `.tiff` | Document AI and Gemini read it separately, so it counts when they agree |
| Excel | `.xlsx` `.xls` | Our own code reads the cells. Gemini is asked only about headings it doesn't know |
| CSV | `.csv` | The same as Excel |

A file can have 50 MB and 1,000 pages. One file can hold many invoices.

</details>

<details>
<summary>Why nothing runs idle, and nothing is lost</summary>

- **Nothing runs while there is no work.** The worker starts on an upload, and exits when it is done.
- **A crash loses no result.** A result and its finished task are saved in one Postgres transaction. Tests stop the worker at every step to prove it.

[ai.md](docs/ai.md) has the prompts, the AI that helped to build it and credit for the data.

</details>

## Database

![Each file is a row in documents. Its pages, tasks, comparisons, invoices and corrections point at it. An invoice has line items, and each value has a row in evidence with its printed text and place, which has its check results](docs/images/schema.svg)

Every value has a row in `evidence` that says where it is printed, or why it is empty. [All 24 tables in full](docs/database.md#diagram)

## Automated tests

| Tests | Passed | Failed |
| --- | --- | --- |
| API and worker | 1,998 | 0 |
| Website | 144 | 0 |
| Browser, desktop and phone | 77, and 1 skipped | 0 |
| Live site, after deploying | 1 | 0 |

From [the run of 25 December 2026](https://github.com/devsouhardo/document-AI-careguide/actions/runs/51813835624), at commit `ae35115`. Nothing is deployed until the first three pass.

<details>
<summary>What the tests cover</summary>

- **API and worker** tests use a real Postgres database.
- **Website** tests run its code alone.
- **Browser** tests use the whole app, with saved replies of the AI. The skipped one resets the demo that everyone shares, so it runs only at desktop size. [The paths they test](docs/browser-tests.md)
- **Live site:** a new scan is read with live AI.
- **The same run** also passed lint, type checks, the build, a scan for secrets and a check of the dependencies for known security bugs.

The 1,998 tests of the API and worker:

| Area | Tests |
| --- | --- |
| Reading: uploads, PDFs, scans, spreadsheets, joining pages into invoices | 426 |
| Signing in, and that nobody reaches the files of others | 360 |
| Comparing and searching | 191 |
| Corrections, and what AI agents may do | 170 |
| Whether a value is proven: sums, places, suppliers, second readings, duplicates | 130 |
| Stopping the worker at every step | 128 |
| Queue, limits, database, deleting, the demo | 136 |
| The evaluations, test files and docs themselves | 457 |

Run them with `make test` and `make e2e`.

</details>

## Evaluation report

30 documents that the system had never seen, read once with live AI on 24 December 2026:

| Measured | Result |
| --- | --- |
| Right values | **83%** (541 of 648) |
| Wrong, and nobody was asked | **1** of the 81 values that weren't flagged |
| Sent to a person | **88%** (567 of 648), most of them right |
| Invented | **1**, which was flagged |

It rarely misleads, and it asked too much to save much work. **The checks ask less since that run.** On the 12 public tuning files, which we may study, 41 of 179 values now go to a person instead of 112, and none is wrong without a question. The unseen files haven't been read again, so the numbers here are from before. [Read the full report](evals/report.md)

<details>
<summary>Results for each kind of file</summary>

| Files | Number | Right values | Wrong, and nobody was asked | Sent to a person | Usual time |
| --- | --- | --- | --- | --- | --- |
| Digital PDF | 9 | 323 of 347 (93%) | 1 of 31 unflagged | 316 of 347 (91%) | 13 s |
| Scan | 5 | 64 of 64 (100%) | 0 of 28 unflagged | 36 of 64 (56%) | 11 s |
| Photo of a receipt | 15 | 135 of 217 (62%) | 0 of 9 unflagged | 208 of 217 (96%) | 17 s |
| Spreadsheet | 1 | 19 of 20 (95%) | 0 of 13 unflagged | 7 of 20 (35%) | 1 s |
| **All** | **30** | **541 of 648 (83%)** | **1 of 81 unflagged (1%)** | **567 of 648 (88%)** | **13 s** |

- **Of the 567 values sent to a person,** 461 were already right.
- **One value was invented**, and it was flagged. The aim was none.
- **Totals on photos are the weakest part:** 1 of 15 was right. All the wrong ones were flagged.
- **30 documents are few.** With 95% certainty, between 74% and 90% of the values are right on files like these.

</details>

<details>
<summary>Other measurements</summary>

On files that we made or tuned with:

| Question | Measured |
| --- | --- |
| Do the checks notice a wrong value? | [2,291 of 2,291](evals/planted/REPORT.md) planted mistakes |
| Are wrongly joined pages flagged? | [170 of 1,689](evals/grouping/README.md) invoices were joined wrongly, and all 170 were flagged |
| Does a comparison miss a difference? | [0 of 7,396](evals/comparisons/REPORT.md) were missed. 1,580 couldn't be compared, and the answer says so |
| Do corrections survive reading a file again? | [148 of 148](evals/report.md#corrections) |
| Do AI agents answer correctly? | [49 of 52](evals/agents/REPORT.md) answers, and the 5 traps held in all 25 tries |
| Does it hold up with 1,000 pages? | [72 minutes and at most 256 MB](evals/large/REPORT.md), with a stand-in for the AI |

[What was tested, and what wasn't](docs/architecture.md#what-was-tested) lists the rest.

</details>

## Run it yourself

You need [Docker](https://docs.docker.com/get-docker/), [uv](https://docs.astral.sh/uv/), [Node 24+](https://nodejs.org/), [pnpm](https://pnpm.io/installation) and `make`. uv downloads the right Python for you.

```sh
git clone https://github.com/devsouhardo/document-AI-careguide
cd document-AI-careguide
make install
make dev
```

The website is at <http://localhost:3000> and the API at <http://localhost:8000/docs>. No account or key is needed: **Open the demo** has finished files there too.

<details>
<summary>Read files of your own</summary>

The finished files work without any of this. Uploading a new one needs an account of your own at Google:

| To read | You need |
| --- | --- |
| Most spreadsheets | Nothing more |
| PDFs with text | A free [Gemini key](https://aistudio.google.com/apikey), as `GEMINI_API_KEY=` in `.env` |
| Scans and photos | The key, and a Google Cloud project with billing. Create a Document AI processor of the type "Enterprise Document OCR", set its full name as `OCR_PROCESSOR=` in `.env`, and run `gcloud auth application-default login`. The first 1,000 pages a month are free |

Restart `make dev` after changing `.env`. Google may use what is sent with a free key, so upload [nothing private](docs/security.md#what-is-not-protected).

To run your own live site, follow [Setting it up from nothing](docs/deploy.md#setting-it-up-from-nothing).

</details>

<details>
<summary>All commands</summary>

`make dev` runs everything, and `make check` runs what CI runs on every push and pull request.

| Command | What it does |
| --- | --- |
| `make install` | Install everything and create `.env` |
| `make dev` | Run the database, API and website |
| `make worker` | Do the waiting background work, then exit |
| `make lint` | Lint and check formatting |
| `make typecheck` | Check types |
| `make test` | Run the tests (starts the database) |
| `make e2e` | Test the main paths in a real browser, see [`docs/browser-tests.md`](docs/browser-tests.md) |
| `make live-check` | Upload one scan to the live site and check [what it reads](docs/deploy.md#the-check-after-each-deployment) |
| `make build` | Build the static website into `web/out` |
| `make planted` | Plant mistakes and count what the checks notice |
| `make grouping` | Count how the pages of mixed files are grouped |
| `make comparisons` | Plant differences between two files and count what is found |
| `make searches` | Run known searches and report what they find |
| `make agents` | Check what an AI agent answered to real tasks |
| `make large` | Put 1,000 pages through everything, with a stand-in for the AI |
| `make final` | Read the 30 unseen files once with the whole system and live AI |
| `make report` | Write [the final evaluation](evals/report.md) from the saved run |
| `make secrets` | Scan the git history for secrets |
| `make audit` | Look for known security bugs in the dependencies |
| `make check` | Everything CI runs |
| `make migrate` | Update the local database to the latest schema |
| `make demo-snapshot` | Read the demo's files again and save what comes out |
| `make db-diagram` | Redraw the schema in `docs/database.md` |
| `make fixtures` | Draw the test files again, with their answers |
| `make db-stop` | Stop the database and storage, and keep their data |

</details>

<details>
<summary>Folders</summary>

| Folder | What is in it |
| --- | --- |
| `api/` | FastAPI app and background worker (Python) |
| `web/` | Website (Next.js, exported as static files) |
| `evals/` | Accuracy measurements with live AI |
| `fixtures/` | Test files with known answers |
| `infra/` | Sets up Google Cloud |
| `scripts/` | Makes the test files, and runs the API for the browser tests |
| `docs/` | How each part works |

</details>

<details>
<summary>Secrets and settings</summary>

Real values live in [Doppler](https://docs.doppler.com/docs/install-cli), in the `careguide` project. You need access to it only to use real services; the local defaults in `.env` are enough for everything above.

```sh
doppler login
doppler setup --no-interactive      # reads doppler.yaml: project careguide, config dev
doppler run -- make dev             # Doppler values win over .env
doppler secrets set GEMINI_API_KEY  # prompts, so the value stays out of your shell history
```

| Config | Used for |
| --- | --- |
| `dev` | Local work |
| `stg` | Not used yet |
| `prd` | The live site. [`docs/deploy.md`](docs/deploy.md) says how it gets there |

| Name | What it is | Where it is set |
| --- | --- | --- |
| `DATABASE_URL` | Postgres connection | `.env.example`, Doppler `dev` and `prd`, Secret Manager |
| `GEMINI_API_KEY` | Reads values from a page, and searches by meaning. The rest works without it | Doppler `dev` and `prd`, Secret Manager |
| `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` | Deploy the website | GitHub Actions secrets |

Settings that aren't secret:

| Name | What it is | Where it is set |
| --- | --- | --- |
| `BUCKET` | Bucket that holds uploaded files | `.env.example`, GitHub Actions variables |
| `SITE_ORIGIN` | The website allowed to call the API | `.env.example`, GitHub Actions variables |
| `WORKER_JOB` | What to start when there is work: a Cloud Run job, or `local` | `.env.example`, `deploy.yml` |
| `OCR_PROCESSOR` | The Document AI processor that reads scans. Without it, only pages with their own text are read | GitHub Actions variables |
| `CLERK_ISSUER` | The Clerk app whose tokens the API accepts | `.env.example`, GitHub Actions variables |
| `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` | The same Clerk app, for the website | `.env.example`, GitHub Actions variable `CLERK_PUBLISHABLE_KEY` |
| `DEMO_OWNER`, `NEXT_PUBLIC_DEMO_EMAIL` | The account that anyone can open as [the demo](docs/demo.md) | `.env.example`, GitHub Actions variables `DEMO_OWNER` and `DEMO_EMAIL` |
| `FILES_KEPT_DAYS` | After how many days a file is deleted for good, 7 without it. Raise the age in `infra/file-cleanup.json` with it | `api/app/settings.py` |
| `STORAGE_EMULATOR_URL` | Local stand-in for the bucket | `.env.example` only |

To add one: set it in Doppler, add its name to this table and to `api/app/settings.py`, and put a harmless local default in `.env.example` if one exists. Never commit a real value: only `.env.example` is tracked, and CI scans every commit.

</details>
