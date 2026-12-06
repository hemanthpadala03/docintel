#!/usr/bin/env bash
# Deploy docintel to Google Cloud Run, next to asrserve in the same project.
# From Google Cloud Shell:  git clone <repo> && cd docintel && bash scripts/deploy_cloudrun.sh
#
# Reuses the Groq key in Secret Manager (secret "groq-api-key"); set GROQ_API_KEY on the first run
# if the secret doesn't exist yet.
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-europe-west1}"
SERVICE="${SERVICE:-docintel}"
REPO="${REPO:-docintel}"
BUCKET="${BUCKET:-${PROJECT_ID}-docintel-data}"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}/${SERVICE}:$(git rev-parse --short HEAD 2>/dev/null || date +%s)"

[ -n "$PROJECT_ID" ] || { echo "Set PROJECT_ID or run: gcloud config set project <id>"; exit 1; }
echo "Project $PROJECT_ID, region $REGION, image $IMAGE"

gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com storage.googleapis.com --project "$PROJECT_ID"

gcloud artifacts repositories describe "$REPO" --location "$REGION" --project "$PROJECT_ID" >/dev/null 2>&1 ||
  gcloud artifacts repositories create "$REPO" --repository-format docker --location "$REGION" --project "$PROJECT_ID"

if ! gcloud secrets describe groq-api-key --project "$PROJECT_ID" >/dev/null 2>&1; then
  [ -n "${GROQ_API_KEY:-}" ] || { echo "First run: export GROQ_API_KEY=... and run again"; exit 1; }
  printf '%s' "$GROQ_API_KEY" | gcloud secrets create groq-api-key --data-file=- --project "$PROJECT_ID"
fi
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
RUNTIME_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"
gcloud secrets add-iam-policy-binding groq-api-key --project "$PROJECT_ID" \
  --member "serviceAccount:${RUNTIME_SA}" --role roles/secretmanager.secretAccessor >/dev/null

gcloud builds submit --project "$PROJECT_ID" --config cloudbuild.yaml --substitutions "_IMAGE=${IMAGE}" .

gcloud storage buckets describe "gs://${BUCKET}" >/dev/null 2>&1 ||
  gcloud storage buckets create "gs://${BUCKET}" --location "$REGION" --project "$PROJECT_ID" --uniform-bucket-level-access
gcloud storage buckets add-iam-policy-binding "gs://${BUCKET}" \
  --member "serviceAccount:${RUNTIME_SA}" --role roles/storage.objectUser >/dev/null

gcloud run deploy "$SERVICE" --project "$PROJECT_ID" --region "$REGION" --image "$IMAGE" \
  --allow-unauthenticated \
  --cpu 1 --memory 1Gi --concurrency 8 --timeout 300 \
  --min-instances 0 --max-instances 1 \
  --execution-environment gen2 \
  --add-volume "name=data,type=cloud-storage,bucket=${BUCKET}" \
  --add-volume-mount "volume=data,mount-path=/data" \
  --set-env-vars "DATA_DIR=/data/docintel,UPLOADS_PER_HOUR=20,QUESTIONS_PER_HOUR=40,MAX_UPLOAD_MB=10" \
  --set-secrets "GROQ_API_KEY=groq-api-key:latest"

gcloud run services describe "$SERVICE" --project "$PROJECT_ID" --region "$REGION" --format 'value(status.url)'
