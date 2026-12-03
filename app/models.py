"""Typed domain models for the 4-stage Autonomous AI Coding Agent pipeline."""

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class JiraTicket:
    key: str
    summary: str
    description: str
    acceptance_criteria: list[str]
    reporter: str
    labels: list[str]
    component: str = "cymbal-billing-service"
    attachments: list[str] = field(default_factory=list)
    priority: str = "High"
    category: str = "Brownfield Bug Fix"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TokenMetric:
    stage: str
    model: str
    thinking_level: str
    backend: str  # "LIVE_VERTEX_AI" | "SIMULATED_FALLBACK"
    input_tokens: int
    cached_tokens: int
    thinking_tokens: int
    output_tokens: int
    estimated_cost_usd: float
    thought_signature_preserved: bool = True
    latency_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TriageResult:
    ambiguity_score: float
    decision: str  # "APPROVED" | "NEEDS_CLARIFICATION"
    target_repo: str
    target_files: list[str]
    skills_to_load: list[str]
    extracted_requirements: list[str]
    clarification_checklist: list[str]
    reasoning: str
    jira_status: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PlanArtifact:
    ticket_key: str
    branch_name: str
    skills_loaded: list[str]
    implicit_cache_prefix: str
    steps: list[str]
    target_files: list[str]
    risk_checks: list[str]
    verification_command: str
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SecurityCheckResult:
    passed: bool
    immutable_paths_checked: bool
    blocked_paths: list[str]
    dependency_allowlist_checked: bool
    blocked_dependencies: list[str]
    diff_budget_ok: bool
    files_changed: int
    lines_changed: int
    sast_findings: list[str]
    verdict: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SandboxAttempt:
    attempt_number: int
    harness: str  # "Google Antigravity CLI (agy) inside Cloud Build Sandbox"
    thought_signature_id: str
    command: str
    exit_code: int
    passed: bool
    stdout: str
    stderr: str
    duration_ms: int
    security_check: SecurityCheckResult | None = None
    failure_analysis: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class WalkthroughArtifact:
    ticket_key: str
    branch_name: str
    summary: str
    architectural_decisions: list[str]
    files_modified: list[str]
    tests_run: int
    tests_passed: int
    ci_attempts_used: int
    cloud_build_id: str
    sast_status: str
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PRSuggestion:
    suggestion_id: str
    file_path: str
    line_number: int
    severity: str  # "MEDIUM" | "LOW" | "SECURITY"
    category: str  # "Hallucinated Path" | "Edge Case" | "Security Hardening"
    title: str
    explanation: str
    original_snippet: str
    suggested_snippet: str
    applied: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PRReviewReport:
    reviewer_model: str
    thinking_level: str
    shared_coder_context: bool
    verdict: str  # "ADVISORY_SUGGESTIONS" | "APPROVED_WITH_NOTES"
    deterministic_gates: dict[str, str]
    summary: str
    suggestions: list[PRSuggestion]
    skill_refinement_note: str
    anti_loop_enforced: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AuditEvent:
    timestamp: str
    stage: str
    level: str  # "INFO" | "SUCCESS" | "WARN" | "ERROR" | "SECURITY"
    component: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PipelineRun:
    run_id: str
    ticket: JiraTicket
    status: str  # QUEUED | TRIAGING | HALTED_CLARIFICATION | IMPLEMENTING | SECURITY_BLOCKED | REVIEWING | READY_FOR_HUMAN | MERGED | FAILED
    current_stage: int  # 0..4
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    ingress_http_status: int = 202
    ingress_latency_ms: int = 0
    hmac_verified: bool = True
    pubsub_message_id: str = ""
    branch_name: str = ""
    pr_number: int | None = None
    pr_merged: bool = False
    merge_commit_sha: str = ""
    triage: TriageResult | None = None
    plan_artifact: PlanArtifact | None = None
    sandbox_attempts: list[SandboxAttempt] = field(default_factory=list)
    walkthrough_artifact: WalkthroughArtifact | None = None
    pr_review: PRReviewReport | None = None
    git_diff: str = ""
    token_metrics: list[TokenMetric] = field(default_factory=list)
    audit_log: list[AuditEvent] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        total_cost = round(sum(m.estimated_cost_usd for m in self.token_metrics), 5)
        total_tokens = sum(
            m.input_tokens + m.thinking_tokens + m.output_tokens for m in self.token_metrics
        )
        total_cached = sum(m.cached_tokens for m in self.token_metrics)
        d = asdict(self)
        d["totals"] = {
            "total_tokens": total_tokens,
            "cached_tokens": total_cached,
            "unified_limit": 1_048_576,
            "estimated_cost_usd": total_cost,
        }
        return d
