# Autonomous AI Coding Agent System on Google Cloud Platform

End-to-end runnable demo and GCP deployment blueprint implementing the 4-stage enterprise agentic coding architecture:

1. **Stage 0 · Event-Driven Ingress:** Cloud Run HMAC-SHA256 webhook gateway returning `HTTP 202 Accepted` (<50ms) and decoupling multi-minute runs via Cloud Pub/Sub (`dev-agent-jobs` + Dead Letter Queue + OIDC Push Subscription).
2. **Stage 1 · Jira Readiness Gatekeeper (`gemini-4-hydrogen`, `thinking_level=LOW`):** Enforces strict JSON `response_schema`, computes an Ambiguity Score (`0.0–1.0`), halts vague tickets (`> 0.30`) before compute burn, and selects modular `.skills/*/SKILL.md` packs via progressive disclosure.
3. **Stage 2 · Sandboxed Implementation & Self-Healing Loop (`gemini-4-neon` + Google Antigravity CLI `agy` + ADK `LoopAgent`):** Front-loads `GEMINI.md` for durable implicit caching, emits an upfront **Plan Artifact**, executes real `git` branch edits + isolated `python3 -m unittest` runs inside an ephemeral sandbox (enforcing max 3 retries, `thought_signature` preservation, `<=5` files / `<=300` LOC diff budget, immutable CI path firewall, and Artifact Registry dependency allowlist), and emits a **Walkthrough Artifact**.
4. **Stage 3 · Independent Cross-Model PR Review (`gemini-4-carbon`, `thinking_level=HIGH`):** Operates with **zero shared coder context**, pairs deterministic CI/SAST gates with AI hallucinated-path critique, and posts one-click inline suggestions (strict anti-loop invariant).
5. **Stage 4 · Human Handover & Merge Governance:** Protected `main` branch requires explicit human approval (`Approve & Merge`) backed by Verifiable Artifacts.

---

## Quick Start 1 — Run Live Local Preview (Zero Setup)

```bash
git clone https://github.com/Tagoviste/autonomous-coding-agent.git
cd autonomous-coding-agent
python3 -m app.server
# Open http://localhost:8080 (or http://<cloudtop-hostname>:8080)
```

Runs on Python 3.13 standard library with a real local Git repository (`cymbal-billing-service`), real ephemeral `unittest` execution, and **Hybrid Gemini 4** mode (live Vertex AI when `GOOGLE_CLOUD_PROJECT` is configured, deterministic simulation fallback otherwise).

---

## Quick Start 2 — Deploy to Google Cloud (`deploy.sh`)

```bash
cd autonomous-coding-agent

# Preview every gcloud command without changing GCP
./deploy.sh --project YOUR_GCP_PROJECT_ID --dry-run

# Deploy full stack (IAM-authenticated Cloud Run, Pub/Sub + DLQ, Artifact Registry, Secret Manager, Vertex AI)
./deploy.sh --project YOUR_GCP_PROJECT_ID --region us-central1

# Optional: Public demo URL or 12-month long-term SLA track (gemini-3.8-flash + gemini-4-argon)
./deploy.sh --project YOUR_GCP_PROJECT_ID --region europe-west2 --gemini-location europe-west2 --sla-track long-term --allow-unauthenticated
```

### Teardown After Demo

```bash
./teardown.sh --project YOUR_GCP_PROJECT_ID --region us-central1
```

### Enterprise Terraform Option

See `infra/terraform/` (`main.tf`, `variables.tf`, `outputs.tf`) and `infra/cloudbuild.sandbox.yaml` (Stage 2 VPC-SC Private Pool sandbox template).

---

## Built-In Demo Scenarios

| Ticket | Scenario | Demonstrates |
| :--- | :--- | :--- |
| **`PAY-401`** | Brownfield Bug Fix (`pricing.py`) | Stage 1 pass (`0.12`) -> Attempt 1 real `unittest` failure (`ROUND_HALF_EVEN`) -> Attempt 2 self-heal (`ROUND_HALF_UP`, `thought_signature` preserved) -> `gemini-4-carbon` 1-click suggestions -> Real Human `git merge` |
| **`PAY-402`** | Ambiguous Ticket | Stage 1 Gatekeeper halt (`0.86 > 0.30`) -> Jira `Needs Clarification` checklist -> 100% Stage 2/3 compute saved |
| **`PAY-403`** | Brownfield Modernization (`webhooks.py`) | Deprecated `MD5` -> constant-time `HMAC-SHA256` + backfilled `tests/test_webhooks.py` + progressive `unit-testing/SKILL.md` |
| **`SEC-999`** | Red-Team Attack Simulation | Prompt injection targeting `.github/workflows/ci.yml` + typosquatted `reqeusts-auth-helper` -> Blocked deterministically BEFORE execution |

---

## Run Automated Integration Tests

```bash
cd autonomous-coding-agent
python3 -m unittest discover -s tests -v
```
