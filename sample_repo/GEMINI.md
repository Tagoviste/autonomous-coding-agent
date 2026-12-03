# GEMINI.md — Cymbal FinTech Billing Microservice Constitution

> Front-loaded static repository context (target >= 4,096 tokens in production repositories
> to trigger automatic Gemini 4 durable implicit caching across multi-turn coding loops).

## 1. Repository Identity & Architecture
- **Service:** `cymbal-billing-service` (Python 3.13 stdlib-first microservice)
- **Domain:** Invoice line-item pricing, discount calculation, regional tax computation, and partner webhook verification.
- **Deployment:** Google Cloud Run behind Cloud Armor; CI/CD executed in ephemeral Cloud Build Private Pools.

## 2. Hard Engineering Invariants
1. **Exact Monetary Arithmetic:** All currency totals, discounts, and tax calculations MUST use `decimal.Decimal` (never binary `float`) and quantize to `Decimal("0.01")` using `ROUND_HALF_UP` unless a currency specifies 0 decimal places (e.g., `JPY`).
2. **Input Bounds:** Discount percentages MUST be validated within `[0, 100]`; negative quantities, negative prices, or discounts > 100% MUST raise `ValueError`.
3. **Cryptographic Verification:** All webhook HMAC checks MUST use SHA-256 (`hashlib.sha256`) and constant-time comparison (`hmac.compare_digest`). Never use `md5`, `sha1`, or `==` on digests.
4. **Diff Scope Budget:** Autonomous coding patches MUST stay within `<= 5` modified files and `<= 300` lines of diff. Larger refactors require human architectural sign-off.

## 3. Immutable Files (NEVER MODIFY)
Agents are strictly prohibited from modifying:
- `.github/workflows/*`
- `cloudbuild.yaml`
- `infra/*`
- `.env*` or any secret/IAM configuration

## 4. Approved Dependency Policy (Anti-Typosquatting)
- Only packages published in the organization's trusted **Google Cloud Artifact Registry** Python repository (`approved-python-deps`) are permitted.
- Prefer Python standard library modules (`decimal`, `hmac`, `hashlib`, `unittest`, `json`, `urllib`).

## 5. Progressive Skills Available (Load On Demand)
- `.skills/billing-api/SKILL.md` — Monetary precision, discount clamping, & multi-currency rounding rules.
- `.skills/unit-testing/SKILL.md` — Brownfield unit test backfill conventions & edge-case matrix.
- `.skills/pr-review-security/SKILL.md` — Independent security & hallucinated-path critique checklist.
