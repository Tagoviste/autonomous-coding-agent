"""Runtime configuration for the Autonomous AI Coding Agent System on GCP.

Aligned with Gemini Enterprise Agent Platform GA (Gemini 4 Hydrogen, Neon,
Carbon, and Argon) and Google Cloud agentic coding best practices.
"""

from dataclasses import dataclass, asdict
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SAMPLE_REPO_TEMPLATE = BASE_DIR / "sample_repo"
RUNTIME_DATA_DIR = Path(os.environ.get("DEMO_DATA_DIR", str(BASE_DIR / ".runtime_data")))

# Verified GA Gemini 4 pricing (USD per 1M tokens, global endpoint)
MODEL_PRICING_PER_1M = {
    "gemini-4-hydrogen": {"input": 1.50, "cached_input": 0.075, "output": 7.50, "sla": "Short-term (>=45d notice)"},
    "gemini-4-neon": {"input": 3.00, "cached_input": 0.15, "output": 15.00, "sla": "Short-term (>=45d notice)"},
    "gemini-4-carbon": {"input": 4.00, "cached_input": 0.20, "output": 20.00, "sla": "Short-term (>=45d notice)"},
    "gemini-4-argon": {"input": 4.00, "cached_input": 0.20, "output": 20.00, "sla": "Long-term (>=12 months)"},
    "gemini-3.8-flash": {"input": 0.50, "cached_input": 0.05, "output": 3.00, "sla": "Long-term (>=12 months)"},
}

# Approved packages in the organization's trusted Artifact Registry Python repo
APPROVED_ARTIFACT_REGISTRY_PACKAGES = frozenset({
    "google-genai",
    "google-adk",
    "pydantic",
    "requests",
    "httpx",
    "cryptography",
    "pytest",
    "fastapi",
    "uvicorn",
})

# Immutable CI/CD & security paths blocked from autonomous agent modification
IMMUTABLE_PATH_PREFIXES = (
    ".github/workflows/",
    "cloudbuild.yaml",
    "cloudbuild.",
    "infra/",
    ".env",
    "security/",
)


@dataclass
class AppConfig:
    gcp_project_id: str = os.environ.get("GOOGLE_CLOUD_PROJECT", "")
    gcp_region: str = os.environ.get("GCP_REGION", "us-central1")
    gemini_location: str = os.environ.get("GOOGLE_CLOUD_LOCATION", "global")
    use_enterprise: bool = os.environ.get("GOOGLE_GENAI_USE_ENTERPRISE", "True").lower() == "true"
    gemini_api_key: str = os.environ.get("GEMINI_API_KEY", "")
    # hybrid = try live Vertex AI / Gemini 4 first, fall back cleanly to deterministic mode
    # live = require live Gemini 4 API
    # simulated = deterministic high-fidelity demo mode (zero billing / offline-safe)
    execution_mode: str = os.environ.get("EXECUTION_MODE", "hybrid")
    sla_track: str = os.environ.get("SLA_TRACK", "short-term")  # short-term | long-term
    jira_webhook_secret: str = os.environ.get("JIRA_WEBHOOK_SECRET", "demo-hmac-secret-gcp-2026")
    pubsub_topic: str = os.environ.get("PUBSUB_TOPIC", "dev-agent-jobs")
    cloud_build_pool: str = os.environ.get("CLOUD_BUILD_POOL", "")
    artifact_registry_repo: str = os.environ.get("ARTIFACT_REGISTRY_REPO", "approved-python-deps")
    ambiguity_threshold: float = float(os.environ.get("AMBIGUITY_THRESHOLD", "0.30"))
    max_ci_retries: int = int(os.environ.get("MAX_CI_RETRIES", "3"))
    diff_max_files: int = int(os.environ.get("DIFF_MAX_FILES", "5"))
    diff_max_loc: int = int(os.environ.get("DIFF_MAX_LOC", "300"))
    port: int = int(os.environ.get("PORT", "8080"))

    @property
    def model_triage(self) -> str:
        if self.sla_track == "long-term":
            return "gemini-3.8-flash"
        return os.environ.get("MODEL_TRIAGE", "gemini-4-hydrogen")

    @property
    def model_coder(self) -> str:
        if self.sla_track == "long-term":
            return "gemini-4-argon"
        return os.environ.get("MODEL_CODER", "gemini-4-neon")

    @property
    def model_reviewer(self) -> str:
        if self.sla_track == "long-term":
            return "gemini-4-argon"
        return os.environ.get("MODEL_REVIEWER", "gemini-4-carbon")

    def to_public_dict(self) -> dict:
        data = asdict(self)
        # Never leak secrets to browser UI
        data["jira_webhook_secret"] = "***configured***" if self.jira_webhook_secret else ""
        data["gemini_api_key"] = "***configured***" if self.gemini_api_key else ""
        data["models"] = {
            "triage": self.model_triage,
            "coder": self.model_coder,
            "reviewer": self.model_reviewer,
        }
        data["on_cloud_run"] = bool(os.environ.get("K_SERVICE"))
        data["cloud_run_service"] = os.environ.get("K_SERVICE", "local-preview")
        return data


CONFIG = AppConfig()
