# Careguide

Upload invoices and receipts, and check only the values the system couldn't confirm. The [roadmap](https://github.com/devsouhardo/document-AI-careguide/issues) lists what is built and what comes next.

## Try it

**[Watch it in 3 minutes](https://careguide.snuggycat.workers.dev/walkthrough.mp4)**, or try it yourself:

1. Open the [live site](https://careguide.snuggycat.workers.dev) and press **Open the demo**. It needs no account.
2. Press **Answer 14 questions**. The first value that couldn't be confirmed is shown beside its place on the page, with the reason.
3. Each question says what to compare. `A` keeps the value, `F` lets you type the right one, and `S` skips it.

Under **Compare**, `supplier-invoices.pdf` and `ledger.xlsx` differ in one total. [The demo](docs/demo.md) is shared by everyone and starts over every day.

[How it is built](docs/architecture.md) has the diagrams, the reasons for the main choices, what was tested and what wasn't. [Use of AI](docs/ai.md) has the prompts, the AI that helped to build it and credit for the data. All other pages are in [`docs/`](docs/README.md).

## How well it works

30 documents that it had never seen were [read once](evals/report.md) by the whole system with live AI:

| | |
| --- | --- |
| Right values | 541 of 648 (83%) |
| Wrong, and nobody was asked | 1 of the 81 values that weren't flagged |
| Sent to a person | 567 of 648 (88%), most of them right |
| Invented | 1, which was flagged |

So it rarely misleads, and it asks too much to save much work yet. Amounts on photos of receipts are the weakest part. [What was tested, and what wasn't](docs/architecture.md#what-was-tested) lists the other measurements.

## Start

You need [Docker](https://docs.docker.com/get-docker/), [uv](https://docs.astral.sh/uv/), [Node 24+](https://nodejs.org/), [pnpm](https://pnpm.io/installation) and `make`. uv downloads the right Python for you.

```sh
git clone https://github.com/devsouhardo/document-AI-careguide
cd document-AI-careguide
make install
make dev
```

The website is at <http://localhost:3000> and the API at <http://localhost:8000/docs>. No account or key is needed: **Open the demo** has finished files there too.

### Read files of your own

The finished files work without any of this. Uploading a new one needs an account of your own at Google:

| To read | You need |
| --- | --- |
| Most spreadsheets | Nothing more |
| PDFs with text | A free [Gemini key](https://aistudio.google.com/apikey), as `GEMINI_API_KEY=` in `.env` |
| Scans and photos | The key, and a Google Cloud project with billing. Create a Document AI processor of the type "Enterprise Document OCR", set its full name as `OCR_PROCESSOR=` in `.env`, and run `gcloud auth application-default login`. The first 1,000 pages a month are free |

Restart `make dev` after changing `.env`. Google may use what is sent with a free key, so upload [nothing private](docs/security.md#what-is-not-protected).

To run your own live site, follow [Setting it up from nothing](docs/deploy.md#setting-it-up-from-nothing).

## Commands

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

CI runs these same commands on every push and pull request.

## Layout

| Folder | What is in it |
| --- | --- |
| `api/` | FastAPI app and background worker (Python) |
| `web/` | Website (Next.js, exported as static files) |
| `evals/` | Accuracy measurements with live AI |
| `fixtures/` | Test files with known answers |
| `infra/` | Sets up Google Cloud |
| `scripts/` | Makes the test files, and runs the API for the browser tests |
| `docs/` | How each part works |

## Secrets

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
