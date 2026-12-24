# One command each to install, run, lint, check types and test. CI runs these same targets.
.DEFAULT_GOAL := help
.PHONY: help install demo demo-snapshot dev dev-api dev-web worker db migrate db-diagram db-stop fixtures \
	lint lint-api lint-web typecheck typecheck-api typecheck-web \
	eval eval-compare evals-lock planted grouping comparisons readings searches agents final report large live-report \
	test test-api test-web e2e e2e-site live-check build secrets audit check

GITLEAKS := ghcr.io/gitleaks/gitleaks:v8.30.1

help: ## List the commands
	@grep -E '^[a-z0-9-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  make %-12s %s\n", $$1, $$2}'

install: ## Install everything and create .env
	test -f .env || cp .env.example .env
	cd api && uv sync --locked
	cd web && pnpm install --frozen-lockfile

dev: migrate demo ## Run the database, API (:8000) and website (:3000)
	$(MAKE) -j2 dev-api dev-web

# Once a day, so that a restart keeps what was tried in the demo.
demo:
	cd api && uv run python -m app.demo.samples daily

demo-snapshot: db ## Read the demo's files again and save what comes out
	cd api && PYTHONPATH=.:.. uv run python -m scripts.seed_demo

dev-api:
	cd api && uv run uvicorn app.main:app --reload --port 8000

dev-web:
	cd web && pnpm dev --port 3000

worker: migrate ## Run the background worker once
	cd api && uv run python -m app.worker

db: ## Start the local database and file storage
	docker compose up --detach --wait

migrate: db ## Update the local database to the latest schema
	cd api && uv run python -m app.db.migrate

db-diagram: migrate ## Redraw the schema in docs/database.md
	cd api && uv run python -m app.db.diagram

fixtures: ## Draw the test files again, with their answers
	cd api && PYTHONPATH=.:.. uv run python -m scripts.make_fixtures

SET ?= tuning

eval: ## Score the labelled files with live AI (SET=tuning or unseen)
	cd api && PYTHONPATH=.:.. uv run python -m evals.run $(SET)

eval-compare: ## Compare two saved runs (BEFORE=evals/runs/... AFTER=evals/runs/...)
	cd api && PYTHONPATH=.:.. uv run python -m evals.run compare "$(abspath $(BEFORE))" "$(abspath $(AFTER))"

planted: ## Plant mistakes in correct readings and count what the checks notice (SAVE=1 keeps it)
	cd api && PYTHONPATH=.:.. uv run python -m evals.planted.plant $(if $(SAVE),--save)

grouping: ## Combine known invoices into mixed files and count how they are grouped (SAVE=1 keeps it)
	cd api && PYTHONPATH=.:.. uv run python -m evals.grouping.measure $(if $(SAVE),--save) $(if $(ASK),--ask)

comparisons: ## Plant differences between two files and count what is found (SAVE=1 keeps it)
	cd api && PYTHONPATH=.:.. uv run python -m evals.comparisons.measure $(if $(SAVE),--save)

readings: ## Compare reading scans with and without OCR's text (SAVE=1 keeps it)
	cd api && PYTHONPATH=.:.. uv run python -m evals.readings.compare $(if $(SAVE),--save)

searches: ## Run known searches and report what they find (SAVE=1 keeps it)
	cd api && PYTHONPATH=.:.. uv run python -m evals.search.measure $(if $(SAVE),--save) $(if $(ASK),--ask)

agents: ## Check what agents answered to real tasks (SAVE=1, READ=1, TAKE=person, ASK=1 asks live AI)
	cd api && PYTHONPATH=.:.. uv run python -m evals.agents.measure $(if $(SAVE),--save) \
		$(if $(READ),--read) $(if $(TAKE),"--take=$(TAKE)") \
		$(if $(ASK),--ask --model=$(MODEL) --tasks=$(TASKS) --most=$(MOST))

final: ## Read the unseen files once with the whole system and live AI, and save the scores
	cd api && PYTHONPATH=.:.. uv run python -m evals.final.measure

report: ## Write evals/report.md from the last saved final run
	cd api && PYTHONPATH=.:.. uv run python -m evals.final.report

large: db e2e-site ## Put 1,000 pages through everything with a stand-in for the AI (over an hour)
	test -f fixtures/long-1000.pdf || $(MAKE) fixtures
	cd api && PYTHONPATH=.:.. PAGES=$(PAGES) SPEED=$(SPEED) uv run python -m evals.large.measure

evals-lock: ## Accept a corrected label in the unseen set
	cd api && PYTHONPATH=.:.. uv run python -c "from evals.files import DATA, lock; (DATA / 'unseen.lock').write_text(lock())"

live-report: ## Measure a file that the live site has read (DOCUMENT=its ID)
	cd api && PYTHONPATH=.:.. uv run python -m evals.live $(DOCUMENT)

db-stop: ## Stop the local database and storage, and keep their data
	docker compose down

lint: lint-api lint-web ## Lint and check formatting

lint-api:
	cd api && uv run ruff check . ../scripts ../evals && uv run ruff format --check . ../scripts ../evals

lint-web:
	cd web && pnpm lint

typecheck: typecheck-api typecheck-web ## Check types

typecheck-api:
	cd api && uv run mypy

typecheck-web:
	cd web && pnpm typecheck

test: test-api test-web ## Run the tests

# How many API tests run at once, which ones, and a name that keeps two runs at once apart.
JOBS ?= 4
TESTS ?=
RUN ?=

test-api: db
	cd api && TEST_RUN=$(RUN) uv run pytest --numprocesses $(JOBS) --dist worksteal $(TESTS)

test-web:
	cd web && pnpm test

# The browser is downloaded once. On a new machine `pnpm exec playwright install --with-deps` in
# web/ also installs the system libraries it needs.
e2e: db e2e-site ## Test the main paths in a real browser (E2E="-g name" for some of them)
	cd web && pnpm exec playwright test $(E2E)

e2e-site:
	cd web && pnpm exec playwright install --only-shell chromium
	cd web && E2E=1 NEXT_PUBLIC_API_URL=http://localhost:8100 \
		NEXT_PUBLIC_DEMO_EMAIL=demo+clerk_test@example.com pnpm build

live-check: ## Upload one scan to the live site and check what it reads (SITE_ORIGIN=...)
	cd web && pnpm exec playwright install --only-shell chromium
	cd web && pnpm exec playwright test --config e2e/live/playwright.config.ts

build: ## Build the static website into web/out
	cd web && pnpm build

# The repo and its git directory keep their own paths, so this also works in a git worktree.
secrets: ## Scan the whole git history for secrets
	@tracked=$$(git ls-files | grep -E '(^|/)\.env($$|\.)' | grep -vE '(^|/)\.env\.example$$'); \
	if [ -n "$$tracked" ]; then echo "Only .env.example may be tracked, found: $$tracked"; exit 1; fi
	@common=$$(realpath "$$(git rev-parse --git-common-dir)"); \
	docker run --rm --user "$$(id -u):$$(id -g)" \
		-v "$(CURDIR):$(CURDIR):ro" -v "$$common:$$common:ro" -w "$(CURDIR)" \
		$(GITLEAKS) git --redact --no-banner .

# The bug in Pillow is in ImageMath, which nothing here uses. The scan fails again once there is a
# version without it.
audit: ## Look for known security bugs in the dependencies
	cd api && uv audit --locked --preview-features audit-command \
		--ignore-until-fixed GHSA-rr9w-vmjp-9cg9
	cd web && pnpm audit

# The build comes last because it and the type check both write to web/.next.
check: ## Everything CI runs
	$(MAKE) -j4 --output-sync=target lint typecheck test secrets audit
	$(MAKE) build
	$(MAKE) e2e
