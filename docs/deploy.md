# Deployment

A push to `main` runs every check, then deploys. If any check fails, the deploy job is skipped. Nothing deploys from a branch or a pull request.

| Part | Runs on | Where it is set up |
| --- | --- | --- |
| Website | Cloudflare Workers, static files only | [`web/wrangler.jsonc`](../web/wrangler.jsonc) |
| API | Cloud Run service `careguide-api` | [`deploy.yml`](../.github/workflows/deploy.yml) |
| Background work and migrations | Cloud Run job `careguide-worker`, same image as the API | [`deploy.yml`](../.github/workflows/deploy.yml) |
| Daily start, for files that waited for a limit and files that are too old | Cloud Scheduler job `careguide-daily` | [`infra/setup.sh`](../infra/setup.sh) |
| Files | A private Cloud Storage bucket | [`infra/setup.sh`](../infra/setup.sh) |
| Database | Neon, Postgres 17, in the same area as the API | Neon console |

The order is: build one image, update the job, migrate the database, read one drawn page with Document AI, deploy the API, put [the demo](demo.md) back as it was, ask `/ready` whether the database and bucket answer, then deploy the website and [check it](#the-check-after-each-deployment). A failed migration stops everything after it, and the old API keeps running. A migration must therefore also work with the API version before it.

## The check after each deployment

Saved replies can't show that a real key, bucket or service has stopped working. So the last job, "Read a new scan on the live site", does what a person does: it signs in, uploads one page, waits for the result and compares the total with the printed one. [`check.spec.ts`](../web/e2e/live/check.spec.ts) draws the page with another total each time, so no saved answer can pass for a new one. Then it deletes the file. It has a Clerk [test account](demo.md#everyone-shares-one-account) of its own.

| What happened | "Read a new scan" | "The live site works" |
| --- | --- | --- |
| The right total was read | Passed | Passed |
| Anything is broken, such as a key that Google refuses | Failed, and so is the deployment | Skipped |
| A limit of the day or month is used up | Passed, with the warning "The live site was not checked" | Skipped, so nothing claims that the site works |

A deployment reads two pages with Document AI, one here and one before the API is deployed. Both count towards the 900 a month. If Document AI fails, the first one stops the deployment, so the second isn't tried again and again.

`make live-check` runs it by hand, and `SITE_ORIGIN=http://localhost:3000 make live-check` against your own machine.

## Limits on cost

| Limit | Value | Where to see it |
| --- | --- | --- |
| Cloud Run spend cap | $5 a month, alerts at 50%, 80% and 100% | Google Cloud console, Billing, Budgets & alerts: "careguide Cloud Run cap" |
| Alert for the whole billing account | $10 a month, alerts only | The same page: "$10 Monthly Budget Alert" |
| API | At most 2 instances, none when idle | `deploy.yml` |
| Background job | 1 task, 30 minutes, 1 retry | `deploy.yml` |
| Reading scans | 900 pages a month, counted by the app. The first 1,000 are free, and this service can't have a spend cap | `ocr_pages_a_month` in [`settings.py`](../api/app/settings.py) |
| Reading with AI | The key has no billing. The app [counts requests](jobs.md#staying-inside-the-free-limits) and pauses at Google's free limits | `ai_limits` and `pages_a_day_each` in the same file |
| Files | Deleted after [7 days](security.md#deleting), and by the bucket itself after 10 once `infra/setup.sh` has applied that rule | `files_kept_days` in the same file, [`infra/file-cleanup.json`](../infra/file-cleanup.json) |
| Images | Deleted after a day, except the latest 3 | [`infra/image-cleanup.json`](../infra/image-cleanup.json) |

Neon sleeps after 5 idle minutes. Nothing polls it: the job starts on upload and once a day, and exits when no work is left, and `/health` never touches it.

## Who can do what

- **GitHub Actions** has no Google key. It trades a short-lived GitHub token for access, which Google accepts only from `main` of this repo.
- **`careguide-deploy`** can push images and deploy. It can't read secrets or files.
- **`careguide-app`** runs the API and the job. It can read its own secrets, use the one bucket, read scans with Document AI and start the job.
- **The bucket** refuses every request that isn't signed, and can't be made public. Browsers may upload to it only from the website.

## Setting it up from nothing

1. Create a Google Cloud project with billing on, and a spend cap and alert as above.
2. Run `infra/setup.sh`. Its first lines list what it needs. It prints the GitHub Actions variables to set.
3. Create a Neon project on Postgres 17 and save its connection string in Doppler: `doppler secrets set DATABASE_URL -c prd`.
4. Copy each secret in `SECRETS` in `infra/setup.sh` from Doppler to Secret Manager. For example:

   ```sh
   doppler secrets get DATABASE_URL -c prd --plain | tr -d '\n' |
     gcloud secrets versions add DATABASE_URL --data-file=-
   ```

5. Create a Cloudflare token from the "Edit Cloudflare Workers" template. Save it and the account ID as the GitHub Actions secrets `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`.
6. Push to `main`.

A changed secret reaches the live site on the next deployment.
