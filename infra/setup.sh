#!/usr/bin/env bash
# Creates everything the live site needs on Google Cloud. Safe to run again: it only adds what is
# missing and resets settings to what is written here. docs/deploy.md explains the parts.
#
#   PROJECT=... BUCKET=... SITE_ORIGIN=... GITHUB_REPO=owner/name infra/setup.sh
set -euo pipefail

: "${PROJECT:?}" "${BUCKET:?}" "${SITE_ORIGIN:?}" "${GITHUB_REPO:?}"
REGION=${REGION:-us-east1}
SECRETS=(DATABASE_URL GEMINI_API_KEY)
FOLDER=$(cd "$(dirname "$0")" && pwd)
NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
APP=careguide-app@$PROJECT.iam.gserviceaccount.com
DEPLOY=careguide-deploy@$PROJECT.iam.gserviceaccount.com
POOL=projects/$NUMBER/locations/global/workloadIdentityPools/github

g() { gcloud --project "$PROJECT" --quiet "$@"; }
have() { g "$@" >/dev/null 2>&1; }
# A new service account can take a few seconds to be accepted by other services.
retry() { for _ in 1 2 3 4 5 6; do "$@" >/dev/null && return; sleep 5; done; return 1; }

g services enable run.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com \
	storage.googleapis.com iamcredentials.googleapis.com sts.googleapis.com \
	documentai.googleapis.com cloudscheduler.googleapis.com

for name in careguide-app careguide-deploy; do
	have iam service-accounts describe "$name@$PROJECT.iam.gserviceaccount.com" ||
		g iam service-accounts create "$name"
done

# Files. No one can make this bucket public, and only the site may upload from a browser.
have storage buckets describe "gs://$BUCKET" ||
	g storage buckets create "gs://$BUCKET" --location="$REGION" \
		--uniform-bucket-level-access --public-access-prevention
cors=$(mktemp)
trap 'rm -f "$cors"' EXIT
sed "s|SITE_ORIGIN|$SITE_ORIGIN|" "$FOLDER/cors.json" >"$cors"
g storage buckets update "gs://$BUCKET" --cors-file="$cors" --public-access-prevention \
	--uniform-bucket-level-access --clear-soft-delete --lifecycle-file="$FOLDER/file-cleanup.json"
retry g storage buckets add-iam-policy-binding "gs://$BUCKET" \
	--member="serviceAccount:$APP" --role=roles/storage.objectUser
# Lets the API see that the bucket exists.
retry g storage buckets add-iam-policy-binding "gs://$BUCKET" \
	--member="serviceAccount:$APP" --role=roles/storage.legacyBucketReader

# Images. Old ones are deleted, so they stay inside the free 0.5 GB.
have artifacts repositories describe careguide --location="$REGION" ||
	g artifacts repositories create careguide --location="$REGION" --repository-format=docker
g artifacts repositories set-cleanup-policies careguide --location="$REGION" \
	--policy="$FOLDER/image-cleanup.json" --no-dry-run >/dev/null
retry g artifacts repositories add-iam-policy-binding careguide --location="$REGION" \
	--member="serviceAccount:$DEPLOY" --role=roles/artifactregistry.writer

# Secrets start empty. Fill them from Doppler as docs/deploy.md shows.
for name in "${SECRETS[@]}"; do
	have secrets describe "$name" || g secrets create "$name" --replication-policy=automatic
	retry g secrets add-iam-policy-binding "$name" \
		--member="serviceAccount:$APP" --role=roles/secretmanager.secretAccessor
done

# Lets the app sign upload links as itself, without a key file.
retry g iam service-accounts add-iam-policy-binding "$APP" \
	--member="serviceAccount:$APP" --role=roles/iam.serviceAccountTokenCreator

# Reads scans. gcloud has no command for this service, so ask it directly.
documentai() {
	curl --fail --silent --show-error --header "Authorization: Bearer $(gcloud auth print-access-token)" \
		--header "x-goog-user-project: $PROJECT" --header 'Content-Type: application/json' "$@" \
		"https://us-documentai.googleapis.com/v1/projects/$PROJECT/locations/us/processors"
}
find_processor() {
	documentai | python3 -c "import json, sys
print(next((one['name'] for one in json.load(sys.stdin).get('processors', [])
            if one['displayName'] == 'careguide-ocr'), ''))"
}
OCR_PROCESSOR=$(find_processor)
if [ -z "$OCR_PROCESSOR" ]; then
	documentai --data '{"type": "OCR_PROCESSOR", "displayName": "careguide-ocr"}' >/dev/null
	OCR_PROCESSOR=$(find_processor)
fi
retry g projects add-iam-policy-binding "$PROJECT" --condition=None \
	--member="serviceAccount:$APP" --role=roles/documentai.apiUser

# Placeholders, so permissions exist before the first deployment replaces them.
have run services describe careguide-api --region="$REGION" ||
	g run deploy careguide-api --region="$REGION" --service-account="$APP" --max-instances=1 \
		--image=us-docker.pkg.dev/cloudrun/container/hello
have run jobs describe careguide-worker --region="$REGION" ||
	g run jobs create careguide-worker --region="$REGION" --service-account="$APP" \
		--image=us-docker.pkg.dev/cloudrun/container/job
g run services add-iam-policy-binding careguide-api --region="$REGION" \
	--member=allUsers --role=roles/run.invoker >/dev/null
retry g run jobs add-iam-policy-binding careguide-worker --region="$REGION" \
	--member="serviceAccount:$APP" --role=roles/run.invoker

# Goes on with files that waited for Google's daily limits, which reset at midnight Pacific time,
# and deletes files that are too old.
daily=(careguide-daily --location="$REGION" --schedule='5 0 * * *' --time-zone=America/Los_Angeles
	--uri="https://run.googleapis.com/v2/projects/$PROJECT/locations/$REGION/jobs/careguide-worker:run"
	--http-method=POST --oauth-service-account-email="$APP")
verb=update
have scheduler jobs describe careguide-daily --location="$REGION" || verb=create
g scheduler jobs "$verb" http "${daily[@]}" >/dev/null

# GitHub signs in with a short-lived token, and only from main of this repo.
have iam workload-identity-pools describe github --location=global ||
	g iam workload-identity-pools create github --location=global
condition="assertion.repository == '$GITHUB_REPO' && assertion.ref == 'refs/heads/main'"
verb=update-oidc
have iam workload-identity-pools providers describe github --location=global \
	--workload-identity-pool=github || verb=create-oidc
g iam workload-identity-pools providers "$verb" github --location=global \
	--workload-identity-pool=github --issuer-uri=https://token.actions.githubusercontent.com \
	--attribute-mapping=google.subject=assertion.sub,attribute.repository=assertion.repository \
	--attribute-condition="$condition"
retry g iam service-accounts add-iam-policy-binding "$DEPLOY" \
	--member="principalSet://iam.googleapis.com/$POOL/attribute.repository/$GITHUB_REPO" \
	--role=roles/iam.workloadIdentityUser
retry g iam service-accounts add-iam-policy-binding "$APP" \
	--member="serviceAccount:$DEPLOY" --role=roles/iam.serviceAccountUser
retry g projects add-iam-policy-binding "$PROJECT" --condition=None \
	--member="serviceAccount:$DEPLOY" --role=roles/run.developer

cat <<DONE

Set these as GitHub Actions variables:
  GCP_PROJECT=$PROJECT
  GCP_REGION=$REGION
  GCP_IDENTITY_PROVIDER=$POOL/providers/github
  BUCKET=$BUCKET
  SITE_ORIGIN=$SITE_ORIGIN
  OCR_PROCESSOR=$OCR_PROCESSOR
  API_URL=$(g run services describe careguide-api --region="$REGION" --format='value(status.url)')
DONE
