#!/usr/bin/env bash
# ==============================================================================
# Clean Teardown Script — Autonomous AI Coding Agent System on GCP
# ==============================================================================
set -euo pipefail

PROJECT_ID="${GOOGLE_CLOUD_PROJECT:-}"
REGION="us-central1"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --project) PROJECT_ID="$2"; shift 2 ;;
    --region) REGION="$2"; shift 2 ;;
    *)
      if [[ -z "${PROJECT_ID}" && "$1" != --* ]]; then
        PROJECT_ID="$1"; shift
      else
        echo "Unknown option: $1" >&2; exit 1
      fi
      ;;
  esac
done

if [[ -z "${PROJECT_ID}" ]]; then
  echo "Usage: ./teardown.sh --project <GCP_PROJECT_ID> [--region us-central1]" >&2
  exit 1
fi

echo "Tearing down Autonomous AI Coding Agent System resources in project=${PROJECT_ID}, region=${REGION}..."

gcloud pubsub subscriptions delete dev-agent-jobs-push --project="${PROJECT_ID}" --quiet 2>/dev/null || true
gcloud pubsub subscriptions delete dev-agent-jobs-dlq-sub --project="${PROJECT_ID}" --quiet 2>/dev/null || true
gcloud pubsub topics delete dev-agent-jobs --project="${PROJECT_ID}" --quiet 2>/dev/null || true
gcloud pubsub topics delete dev-agent-jobs-dlq --project="${PROJECT_ID}" --quiet 2>/dev/null || true
gcloud run services delete coding-agent-control-plane --project="${PROJECT_ID}" --region="${REGION}" --quiet 2>/dev/null || true
gcloud secrets delete jira-webhook-hmac-secret --project="${PROJECT_ID}" --quiet 2>/dev/null || true
gcloud artifacts repositories delete coding-agent-repo --location="${REGION}" --project="${PROJECT_ID}" --quiet 2>/dev/null || true
gcloud artifacts repositories delete approved-python-deps --location="${REGION}" --project="${PROJECT_ID}" --quiet 2>/dev/null || true
gcloud iam service-accounts delete "coding-agent-runtime-sa@${PROJECT_ID}.iam.gserviceaccount.com" --project="${PROJECT_ID}" --quiet 2>/dev/null || true
gcloud iam service-accounts delete "pubsub-invoker-sa@${PROJECT_ID}.iam.gserviceaccount.com" --project="${PROJECT_ID}" --quiet 2>/dev/null || true

echo "✅ Teardown complete for project ${PROJECT_ID}."
