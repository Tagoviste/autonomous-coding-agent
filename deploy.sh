#!/usr/bin/env bash
# ==============================================================================
# Autonomous AI Coding Agent System — End-to-End GCP Deployment Script
# ==============================================================================
# Provisions & deploys the complete Google Cloud reference stack:
#   1. Required Google Cloud APIs (Cloud Run, Pub/Sub, Cloud Build, Artifact
#      Registry, Vertex AI / Agent Platform, Secret Manager, IAM)
#   2. Least-privilege Service Accounts (runtime SA + Pub/Sub OIDC invoker SA)
#   3. Artifact Registry Docker repo + trusted Python allowlist repo
#   4. Secret Manager HMAC secret for Jira/GitHub webhook ingress
#   5. Cloud Pub/Sub topic (dev-agent-jobs) + Dead Letter Queue + OIDC Push Sub
#   6. Cloud Build container image build & push (zero local Docker required)
#   7. Cloud Run Control Plane & Ingress Gateway wired to Gemini 4 on Vertex AI
#   8. Post-deploy healthcheck & signed webhook curl verification output
#
# Usage:
#   ./deploy.sh --project MY_GCP_PROJECT_ID [options]
#
# Options:
#   --project <ID>              Target GCP Project ID (or $GOOGLE_CLOUD_PROJECT)
#   --region <REGION>           Cloud Run / AR region (default: us-central1)
#   --gemini-location <LOC>     Vertex AI Gemini 4 endpoint (default: global)
#   --sla-track <TRACK>         short-term (hydrogen/neon/carbon) | long-term (3.8-flash/argon)
#   --execution-mode <MODE>     hybrid (default) | live | simulated
#   --private-pool <POOL_NAME>  Optional Cloud Build Private Pool resource name
#   --allow-unauthenticated     Allow public unauthenticated demo access on Cloud Run
#   --dry-run                   Print every gcloud command without executing changes
#   -h, --help                  Show this help message
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

PROJECT_ID="${GOOGLE_CLOUD_PROJECT:-}"
REGION="us-central1"
GEMINI_LOCATION="global"
SLA_TRACK="short-term"
EXECUTION_MODE="hybrid"
PRIVATE_POOL=""
ALLOW_UNAUTH="false"
DRY_RUN="false"

# Resource naming constants
SERVICE_NAME="coding-agent-control-plane"
AR_DOCKER_REPO="coding-agent-repo"
AR_PYTHON_REPO="approved-python-deps"
PUBSUB_TOPIC="dev-agent-jobs"
PUBSUB_DLQ_TOPIC="dev-agent-jobs-dlq"
PUBSUB_DLQ_SUB="dev-agent-jobs-dlq-sub"
PUBSUB_PUSH_SUB="dev-agent-jobs-push"
HMAC_SECRET_NAME="jira-webhook-hmac-secret"
RUNTIME_SA_NAME="coding-agent-runtime-sa"
INVOKER_SA_NAME="pubsub-invoker-sa"

usage() {
  sed -n '2,28p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --project) PROJECT_ID="$2"; shift 2 ;;
    --region) REGION="$2"; shift 2 ;;
    --gemini-location) GEMINI_LOCATION="$2"; shift 2 ;;
    --sla-track) SLA_TRACK="$2"; shift 2 ;;
    --execution-mode) EXECUTION_MODE="$2"; shift 2 ;;
    --private-pool) PRIVATE_POOL="$2"; shift 2 ;;
    --allow-unauthenticated) ALLOW_UNAUTH="true"; shift ;;
    --dry-run) DRY_RUN="true"; shift ;;
    -h|--help) usage ;;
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
  echo "ERROR: --project <GCP_PROJECT_ID> is required (or set GOOGLE_CLOUD_PROJECT)." >&2
  exit 1
fi

if [[ "${SLA_TRACK}" != "short-term" && "${SLA_TRACK}" != "long-term" ]]; then
  echo "ERROR: --sla-track must be 'short-term' or 'long-term'." >&2
  exit 1
fi

run_cmd() {
  if [[ "${DRY_RUN}" == "true" ]]; then
    printf '[DRY-RUN] '
    printf '%q ' "$@"
    printf '\n'
  else
    "$@"
  fi
}

run_cmd_quiet() {
  if [[ "${DRY_RUN}" == "true" ]]; then
    printf '[DRY-RUN] '
    printf '%q ' "$@"
    printf '\n'
  else
    "$@" >/dev/null
  fi
}

step() {
  echo ""
  echo "================================================================================"
  echo "▶ $1"
  echo "================================================================================"
}

RUNTIME_SA_EMAIL="${RUNTIME_SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
INVOKER_SA_EMAIL="${INVOKER_SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
IMAGE_URI="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_DOCKER_REPO}/${SERVICE_NAME}:latest"

# ------------------------------------------------------------------------------
# 1. Preflight Checks
# ------------------------------------------------------------------------------
step "1/8 · Preflight checks (gcloud, project, active identity)"
command -v gcloud >/dev/null 2>&1 || { echo "ERROR: gcloud CLI not found on PATH."; exit 1; }
echo "  Project ID:       ${PROJECT_ID}"
echo "  Cloud Run Region: ${REGION}"
echo "  Gemini Location:  ${GEMINI_LOCATION}"
echo "  SLA Track:        ${SLA_TRACK}"
echo "  Execution Mode:   ${EXECUTION_MODE}"
echo "  Public Access:    ${ALLOW_UNAUTH}"
echo "  Dry Run:          ${DRY_RUN}"

if [[ "${DRY_RUN}" != "true" ]]; then
  ACTIVE_ACCT=$(gcloud auth list --filter=status:ACTIVE --format="value(account)" | head -n 1 || true)
  if [[ -z "${ACTIVE_ACCT}" ]]; then
    echo "ERROR: No active gcloud account. Run 'gcloud auth login' first." >&2
    exit 1
  fi
  echo "  Active Account:   ${ACTIVE_ACCT}"
  PROJECT_NUMBER=$(gcloud projects describe "${PROJECT_ID}" --format="value(projectNumber)")
  echo "  Project Number:   ${PROJECT_NUMBER}"
else
  PROJECT_NUMBER="000000000000"
fi
PUBSUB_SERVICE_AGENT="service-${PROJECT_NUMBER}@gcp-sa-pubsub.iam.gserviceaccount.com"

# ------------------------------------------------------------------------------
# 2. Enable Required Google Cloud APIs
# ------------------------------------------------------------------------------
step "2/8 · Enabling required Google Cloud APIs"
APIS=(
  run.googleapis.com
  pubsub.googleapis.com
  cloudbuild.googleapis.com
  artifactregistry.googleapis.com
  aiplatform.googleapis.com
  secretmanager.googleapis.com
  iam.googleapis.com
)
run_cmd gcloud services enable "${APIS[@]}" --project="${PROJECT_ID}" --quiet

# ------------------------------------------------------------------------------
# 3. Provision Least-Privilege Service Accounts (PoLP)
# ------------------------------------------------------------------------------
step "3/8 · Creating least-privilege Service Accounts & IAM bindings"
if [[ "${DRY_RUN}" == "true" ]] || ! gcloud iam service-accounts describe "${RUNTIME_SA_EMAIL}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  run_cmd gcloud iam service-accounts create "${RUNTIME_SA_NAME}" \
    --project="${PROJECT_ID}" \
    --display-name="Autonomous Coding Agent Runtime SA"
fi

if [[ "${DRY_RUN}" == "true" ]] || ! gcloud iam service-accounts describe "${INVOKER_SA_EMAIL}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  run_cmd gcloud iam service-accounts create "${INVOKER_SA_NAME}" \
    --project="${PROJECT_ID}" \
    --display-name="Pub/Sub Push Invoker SA (Cloud Run)"
fi

RUNTIME_ROLES=(
  roles/aiplatform.user
  roles/pubsub.publisher
  roles/cloudbuild.builds.editor
  roles/secretmanager.secretAccessor
  roles/logging.logWriter
)
for ROLE in "${RUNTIME_ROLES[@]}"; do
  run_cmd_quiet gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member="serviceAccount:${RUNTIME_SA_EMAIL}" \
    --role="${ROLE}" \
    --condition=None \
    --quiet
done

# Allow Pub/Sub service agent to mint OIDC tokens for push delivery
run_cmd_quiet gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${PUBSUB_SERVICE_AGENT}" \
  --role="roles/iam.serviceAccountTokenCreator" \
  --condition=None \
  --quiet

# ------------------------------------------------------------------------------
# 4. Provision Artifact Registry (Docker + Trusted Python Allowlist Repo)
# ------------------------------------------------------------------------------
step "4/8 · Provisioning Artifact Registry (Container + Anti-Typosquatting Python Repo)"
if [[ "${DRY_RUN}" == "true" ]] || ! gcloud artifacts repositories describe "${AR_DOCKER_REPO}" --location="${REGION}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  run_cmd gcloud artifacts repositories create "${AR_DOCKER_REPO}" \
    --project="${PROJECT_ID}" \
    --location="${REGION}" \
    --repository-format=docker \
    --description="Container images for Autonomous AI Coding Agent Control Plane"
fi

if [[ "${DRY_RUN}" == "true" ]] || ! gcloud artifacts repositories describe "${AR_PYTHON_REPO}" --location="${REGION}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  run_cmd gcloud artifacts repositories create "${AR_PYTHON_REPO}" \
    --project="${PROJECT_ID}" \
    --location="${REGION}" \
    --repository-format=python \
    --description="Organization-approved Python packages (anti-typosquatting allowlist)"
fi

# ------------------------------------------------------------------------------
# 5. Provision Secret Manager HMAC Webhook Secret
# ------------------------------------------------------------------------------
step "5/8 · Creating Jira/GitHub Webhook HMAC Secret in Secret Manager"
if [[ "${DRY_RUN}" == "true" ]]; then
  run_cmd gcloud secrets create "${HMAC_SECRET_NAME}" --project="${PROJECT_ID}" --replication-policy="automatic"
  echo "[DRY-RUN] openssl rand -hex 32 | gcloud secrets versions add ${HMAC_SECRET_NAME} --project=${PROJECT_ID} --data-file=-"
else
  if ! gcloud secrets describe "${HMAC_SECRET_NAME}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
    gcloud secrets create "${HMAC_SECRET_NAME}" \
      --project="${PROJECT_ID}" \
      --replication-policy="automatic"
    openssl rand -hex 32 | tr -d '\n' | gcloud secrets versions add "${HMAC_SECRET_NAME}" \
      --project="${PROJECT_ID}" \
      --data-file=- >/dev/null
    echo "  Created new cryptographically random HMAC secret '${HMAC_SECRET_NAME}'."
  else
    echo "  Secret '${HMAC_SECRET_NAME}' already exists; preserving existing version."
  fi
fi

# ------------------------------------------------------------------------------
# 6. Provision Cloud Pub/Sub Event-Driven Backbone + Dead Letter Queue
# ------------------------------------------------------------------------------
step "6/8 · Provisioning Cloud Pub/Sub Topic (${PUBSUB_TOPIC}) + Dead Letter Queue"
if [[ "${DRY_RUN}" == "true" ]] || ! gcloud pubsub topics describe "${PUBSUB_TOPIC}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  run_cmd gcloud pubsub topics create "${PUBSUB_TOPIC}" --project="${PROJECT_ID}"
fi
if [[ "${DRY_RUN}" == "true" ]] || ! gcloud pubsub topics describe "${PUBSUB_DLQ_TOPIC}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  run_cmd gcloud pubsub topics create "${PUBSUB_DLQ_TOPIC}" --project="${PROJECT_ID}"
fi
if [[ "${DRY_RUN}" == "true" ]] || ! gcloud pubsub subscriptions describe "${PUBSUB_DLQ_SUB}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  run_cmd gcloud pubsub subscriptions create "${PUBSUB_DLQ_SUB}" \
    --project="${PROJECT_ID}" \
    --topic="${PUBSUB_DLQ_TOPIC}"
fi

# Grant Pub/Sub service agent permission to forward undeliverable messages to DLQ
run_cmd_quiet gcloud pubsub topics add-iam-policy-binding "${PUBSUB_DLQ_TOPIC}" \
  --project="${PROJECT_ID}" \
  --member="serviceAccount:${PUBSUB_SERVICE_AGENT}" \
  --role="roles/pubsub.publisher" \
  --quiet

# ------------------------------------------------------------------------------
# 7. Build Container Image via Cloud Build & Deploy to Cloud Run
# ------------------------------------------------------------------------------
step "7/8 · Building container with Cloud Build & deploying to Cloud Run"
run_cmd gcloud builds submit "${SCRIPT_DIR}" \
  --project="${PROJECT_ID}" \
  --config="${SCRIPT_DIR}/infra/cloudbuild.deploy.yaml" \
  --substitutions="_IMAGE_URI=${IMAGE_URI}"

ENV_VARS="GOOGLE_CLOUD_PROJECT=${PROJECT_ID},GCP_REGION=${REGION},GOOGLE_CLOUD_LOCATION=${GEMINI_LOCATION},GOOGLE_GENAI_USE_ENTERPRISE=True,EXECUTION_MODE=${EXECUTION_MODE},SLA_TRACK=${SLA_TRACK},PUBSUB_TOPIC=${PUBSUB_TOPIC},ARTIFACT_REGISTRY_REPO=${AR_PYTHON_REPO}"
if [[ -n "${PRIVATE_POOL}" ]]; then
  ENV_VARS="${ENV_VARS},CLOUD_BUILD_POOL=${PRIVATE_POOL}"
fi

DEPLOY_ARGS=(
  gcloud run deploy "${SERVICE_NAME}"
  --project="${PROJECT_ID}"
  --region="${REGION}"
  --image="${IMAGE_URI}"
  --service-account="${RUNTIME_SA_EMAIL}"
  --set-env-vars="${ENV_VARS}"
  --set-secrets="JIRA_WEBHOOK_SECRET=${HMAC_SECRET_NAME}:latest"
  --memory=1Gi
  --cpu=1
  --timeout=600
  --min-instances=0
  --max-instances=5
  --quiet
)
if [[ "${ALLOW_UNAUTH}" == "true" ]]; then
  DEPLOY_ARGS+=(--allow-unauthenticated)
else
  DEPLOY_ARGS+=(--no-allow-unauthenticated)
fi
run_cmd "${DEPLOY_ARGS[@]}"

if [[ "${DRY_RUN}" == "true" ]]; then
  SERVICE_URL="https://${SERVICE_NAME}-<hash>.a.run.app"
else
  SERVICE_URL=$(gcloud run services describe "${SERVICE_NAME}" \
    --project="${PROJECT_ID}" \
    --region="${REGION}" \
    --format="value(status.url)")
fi

# Grant ONLY the Pub/Sub invoker SA roles/run.invoker on the deployed Cloud Run service
run_cmd_quiet gcloud run services add-iam-policy-binding "${SERVICE_NAME}" \
  --project="${PROJECT_ID}" \
  --region="${REGION}" \
  --member="serviceAccount:${INVOKER_SA_EMAIL}" \
  --role="roles/run.invoker" \
  --quiet

# Wire authenticated OIDC Push Subscription -> /pubsub/push
if [[ "${DRY_RUN}" == "true" ]] || ! gcloud pubsub subscriptions describe "${PUBSUB_PUSH_SUB}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  run_cmd gcloud pubsub subscriptions create "${PUBSUB_PUSH_SUB}" \
    --project="${PROJECT_ID}" \
    --topic="${PUBSUB_TOPIC}" \
    --push-endpoint="${SERVICE_URL}/pubsub/push" \
    --push-auth-service-account="${INVOKER_SA_EMAIL}" \
    --dead-letter-topic="${PUBSUB_DLQ_TOPIC}" \
    --max-delivery-attempts=5 \
    --ack-deadline=600 \
    --min-retry-delay=10s \
    --max-retry-delay=120s
else
  run_cmd gcloud pubsub subscriptions modify-push-config "${PUBSUB_PUSH_SUB}" \
    --project="${PROJECT_ID}" \
    --push-endpoint="${SERVICE_URL}/pubsub/push" \
    --push-auth-service-account="${INVOKER_SA_EMAIL}"
fi

run_cmd_quiet gcloud pubsub subscriptions add-iam-policy-binding "${PUBSUB_PUSH_SUB}" \
  --project="${PROJECT_ID}" \
  --member="serviceAccount:${PUBSUB_SERVICE_AGENT}" \
  --role="roles/pubsub.subscriber" \
  --quiet

# ------------------------------------------------------------------------------
# 8. Post-Deploy Smoke Test & Summary
# ------------------------------------------------------------------------------
step "8/8 · Deployment complete & verification commands"
if [[ "${DRY_RUN}" != "true" ]]; then
  echo "Checking ${SERVICE_URL}/healthz ..."
  if [[ "${ALLOW_UNAUTH}" == "true" ]]; then
    curl -fsS "${SERVICE_URL}/healthz" | head -c 400; echo ""
  else
    ID_TOKEN=$(gcloud auth print-identity-token 2>/dev/null || true)
    if [[ -n "${ID_TOKEN}" ]]; then
      curl -fsS -H "Authorization: Bearer ${ID_TOKEN}" "${SERVICE_URL}/healthz" | head -c 400; echo ""
    else
      echo "  (Service is IAM-authenticated; run 'gcloud run services proxy ${SERVICE_NAME} --region=${REGION} --project=${PROJECT_ID}' to browse locally.)"
    fi
  fi
fi

cat <<EOF

================================================================================
✅ Autonomous AI Coding Agent System Deployed on GCP
================================================================================
Control Plane URL:      ${SERVICE_URL}
Pub/Sub Topic + DLQ:    ${PUBSUB_TOPIC}  ->  ${PUBSUB_DLQ_TOPIC}
Push Subscription:      ${PUBSUB_PUSH_SUB} (OIDC auth via ${INVOKER_SA_EMAIL})
Artifact Registry:      ${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_DOCKER_REPO}
Trusted Python Repo:    ${REGION}-python.pkg.dev/${PROJECT_ID}/${AR_PYTHON_REPO}
HMAC Secret:            projects/${PROJECT_ID}/secrets/${HMAC_SECRET_NAME}
Gemini 4 Track:         ${SLA_TRACK} (location=${GEMINI_LOCATION}, mode=${EXECUTION_MODE})

▶ Open UI securely (when deployed without --allow-unauthenticated):
  gcloud run services proxy ${SERVICE_NAME} --project=${PROJECT_ID} --region=${REGION} --port=8080

▶ Test signed Jira webhook ingress (returns HTTP 202 Accepted):
  SECRET=\$(gcloud secrets versions access latest --secret=${HMAC_SECRET_NAME} --project=${PROJECT_ID})
  BODY='{"scenario_key":"PAY-401"}'
  SIG="sha256=\$(printf '%s' "\$BODY" | openssl dgst -sha256 -hmac "\$SECRET" | awk '{print \$2}')"
  curl -i -X POST "${SERVICE_URL}/webhooks/jira" \\
    -H "Content-Type: application/json" \\
    -H "X-Hub-Signature-256: \${SIG}" \\
    -d "\$BODY"

▶ Clean up all resources after your demo:
  ./teardown.sh --project ${PROJECT_ID} --region ${REGION}
================================================================================
EOF
