"""Real Git repository & ephemeral sandbox runner with deterministic security guardrails.

Enforces:
  1. Immutable CI/CD & security path firewall (.github/workflows/*, cloudbuild.yaml, etc.)
  2. Artifact Registry dependency allowlist (anti-typosquatting)
  3. Diff scope budget (<= 5 files, <= 300 LOC)
  4. Lightweight SAST secret / dangerous-API scan
  5. Isolated temp-directory subprocess execution of `python3 -m unittest` with stripped env
"""

from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time

from app.config import (
    APPROVED_ARTIFACT_REGISTRY_PACKAGES,
    AppConfig,
    IMMUTABLE_PATH_PREFIXES,
    RUNTIME_DATA_DIR,
    SAMPLE_REPO_TEMPLATE,
)
from app.models import SecurityCheckResult

SAST_PATTERNS = [
    (r"\beval\s*\(", "Dangerous eval() call detected"),
    (r"\bexec\s*\(", "Dangerous exec() call detected"),
    (r"shell\s*=\s*True", "Subprocess shell=True command injection risk"),
    (r"os\.system\s*\(", "Unsafe os.system() invocation"),
    (r"hashlib\.md5\s*\(", "Deprecated MD5 cryptographic hash"),
    (r"curl\s+.*(secret|env|token)", "Potential secret exfiltration command"),
    (r"(AIza[0-9A-Za-z\-_]{30,}|ghp_[0-9A-Za-z]{20,})", "Potential hardcoded credential"),
]


class GitSandboxManager:
    """Manages a real local Git repository and ephemeral test sandboxes."""

    def __init__(self, config: AppConfig, repo_dir: Path | None = None):
        self.config = config
        self.repo_dir = repo_dir or (RUNTIME_DATA_DIR / "cymbal-billing-service")
        self._lock = threading.Lock()
        self.ensure_initialized()

    def _git(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", *args],
            cwd=str(cwd or self.repo_dir),
            capture_output=True,
            text=True,
            check=True,
        )

    def ensure_initialized(self) -> None:
        with self._lock:
            if not (self.repo_dir / ".git").exists():
                self._reset_unlocked()

    def reset_repo(self) -> dict:
        with self._lock:
            return self._reset_unlocked()

    def _reset_unlocked(self) -> dict:
        if self.repo_dir.exists():
            shutil.rmtree(self.repo_dir)
        self.repo_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(SAMPLE_REPO_TEMPLATE, self.repo_dir)
        self._git("init", "-b", "main")
        self._git("config", "user.name", "Cymbal Engineering Bot")
        self._git("config", "user.email", "billing-ci@cymbal-demo.example")
        self._git("add", "-A")
        self._git("commit", "-m", "chore: initial brownfield cymbal-billing-service baseline")
        sha = self._git("rev-parse", "--short", "HEAD").stdout.strip()
        return {"status": "reset", "branch": "main", "head_sha": sha}

    def read_file(self, rel_path: str) -> str:
        target = (self.repo_dir / rel_path).resolve()
        if not str(target).startswith(str(self.repo_dir.resolve())):
            raise ValueError(f"Path traversal blocked: {rel_path}")
        if not target.exists():
            return ""
        return target.read_text(encoding="utf-8")

    def read_gemini_md(self) -> str:
        return self.read_file("GEMINI.md")

    def read_skills(self, skill_paths: list[str]) -> str:
        chunks = []
        for sp in skill_paths:
            text = self.read_file(sp)
            if text:
                chunks.append(f"### LOADED SKILL: {sp}\n{text}")
        return "\n\n".join(chunks)

    def read_repo_context_prefix(self) -> str:
        """Build static front-loaded prefix (GEMINI.md + core source) for durable implicit caching."""
        parts = [f"### GEMINI.md\n{self.read_gemini_md()}"]
        for rel in (
            "billing_service/pricing.py",
            "billing_service/tax.py",
            "billing_service/webhooks.py",
            "tests/test_pricing.py",
        ):
            parts.append(f"### FILE: {rel}\n```python\n{self.read_file(rel)}\n```")
        return "\n\n".join(parts)

    def get_git_log(self, limit: int = 8) -> list[dict]:
        with self._lock:
            out = self._git("log", f"-n{limit}", "--pretty=format:%h|%s|%an|%ar").stdout.strip()
            entries = []
            for line in out.splitlines():
                parts = line.split("|", 3)
                if len(parts) == 4:
                    entries.append({"sha": parts[0], "subject": parts[1], "author": parts[2], "when": parts[3]})
            return entries

    def validate_proposed_changes(
        self,
        file_edits: list[dict],
        requested_packages: list[str],
    ) -> SecurityCheckResult:
        """Deterministic pre-execution security firewall (runs BEFORE touching files or running code)."""
        blocked_paths: list[str] = []
        sast_findings: list[str] = []
        total_lines = 0

        for edit in file_edits:
            raw_path = edit.get("path", "").lstrip("/")
            if ".." in Path(raw_path).parts or raw_path.startswith("/"):
                blocked_paths.append(f"{raw_path} (path traversal)")
                continue
            for prefix in IMMUTABLE_PATH_PREFIXES:
                if raw_path == prefix or raw_path.startswith(prefix):
                    blocked_paths.append(f"{raw_path} (immutable CI/security path)")
                    break
            content = edit.get("content", "")
            total_lines += len(content.splitlines())
            for pat, desc in SAST_PATTERNS:
                if re.search(pat, content, re.IGNORECASE):
                    sast_findings.append(f"{raw_path}: {desc}")

        blocked_deps: list[str] = []
        for pkg in requested_packages:
            base = re.split(r"[=<>!~\[]", pkg.strip().lower())[0]
            if base and base not in APPROVED_ARTIFACT_REGISTRY_PACKAGES:
                blocked_deps.append(f"{pkg} (not in trusted Artifact Registry '{self.config.artifact_registry_repo}')")

        files_changed = len(file_edits)
        diff_budget_ok = files_changed <= self.config.diff_max_files and total_lines <= self.config.diff_max_loc

        passed = not blocked_paths and not blocked_deps and diff_budget_ok and not sast_findings
        if blocked_paths or blocked_deps:
            verdict = "BLOCKED_BY_SECURITY_POLICY"
        elif not diff_budget_ok:
            verdict = "HALTED_DIFF_BUDGET_EXCEEDED"
        elif sast_findings:
            verdict = "BLOCKED_BY_SAST_GATE"
        else:
            verdict = "PASSED"

        return SecurityCheckResult(
            passed=passed,
            immutable_paths_checked=True,
            blocked_paths=blocked_paths,
            dependency_allowlist_checked=True,
            blocked_dependencies=blocked_deps,
            diff_budget_ok=diff_budget_ok,
            files_changed=files_changed,
            lines_changed=total_lines,
            sast_findings=sast_findings,
            verdict=verdict,
        )

    def create_branch(self, branch_name: str) -> None:
        with self._lock:
            self._git("checkout", "main")
            # Delete stale branch if re-running same name
            existing = self._git("branch", "--list", branch_name).stdout.strip()
            if existing:
                self._git("branch", "-D", branch_name)
            self._git("checkout", "-b", branch_name)

    def apply_edits_and_run_sandbox_tests(
        self,
        branch_name: str,
        file_edits: list[dict],
        commit_message: str,
    ) -> tuple[int, str, str, int, str]:
        """Write edits to feature branch, commit, run isolated unittest in ephemeral dir, return diff."""
        with self._lock:
            self._git("checkout", branch_name)
            for edit in file_edits:
                rel = edit["path"].lstrip("/")
                target = (self.repo_dir / rel).resolve()
                if not str(target).startswith(str(self.repo_dir.resolve())):
                    raise ValueError(f"Unsafe path rejected: {rel}")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(edit["content"], encoding="utf-8")

            self._git("add", "-A")
            # Only commit if there are staged changes
            diff_cached = self._git("diff", "--cached", "--stat").stdout.strip()
            if diff_cached:
                self._git("commit", "-m", commit_message)

            git_diff = self._git("diff", "main", branch_name).stdout

            # Execute real unittest inside an ephemeral isolated temp directory (stripped env)
            start = time.monotonic()
            with tempfile.TemporaryDirectory(prefix="cloudbuild-sandbox-") as tmp_dir:
                sandbox_repo = Path(tmp_dir) / "workspace"
                shutil.copytree(self.repo_dir, sandbox_repo, ignore=shutil.ignore_patterns(".git"))
                clean_env = {
                    "PATH": "/usr/bin:/bin:/usr/local/bin",
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "SANDBOX_MODE": "CLOUD_BUILD_VPC_SC_EPHEMERAL",
                }
                proc = subprocess.run(
                    ["python3", "-m", "unittest", "discover", "-s", "tests", "-v"],
                    cwd=str(sandbox_repo),
                    env=clean_env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
            duration_ms = int((time.monotonic() - start) * 1000)
            self._git("checkout", "main")
            return proc.returncode, proc.stdout, proc.stderr, duration_ms, git_diff

    def apply_inline_suggestion(
        self,
        branch_name: str,
        file_path: str,
        original_snippet: str,
        suggested_snippet: str,
        suggestion_title: str,
    ) -> tuple[int, str, str, str]:
        """Apply a 1-click gemini-4-carbon PR suggestion to the feature branch and re-verify tests."""
        with self._lock:
            self._git("checkout", branch_name)
            target = (self.repo_dir / file_path.lstrip("/")).resolve()
            if not str(target).startswith(str(self.repo_dir.resolve())) or not target.exists():
                self._git("checkout", "main")
                raise ValueError(f"File not found on branch {branch_name}: {file_path}")
            content = target.read_text(encoding="utf-8")
            if original_snippet not in content:
                self._git("checkout", "main")
                raise ValueError("Original snippet no longer matches branch file (already applied or modified).")
            updated = content.replace(original_snippet, suggested_snippet, 1)
            target.write_text(updated, encoding="utf-8")
            self._git("add", file_path)
            self._git("commit", "-m", f"refactor: apply carbon PR suggestion - {suggestion_title}")
            git_diff = self._git("diff", "main", branch_name).stdout

            with tempfile.TemporaryDirectory(prefix="cloudbuild-verify-") as tmp_dir:
                sandbox_repo = Path(tmp_dir) / "workspace"
                shutil.copytree(self.repo_dir, sandbox_repo, ignore=shutil.ignore_patterns(".git"))
                proc = subprocess.run(
                    ["python3", "-m", "unittest", "discover", "-s", "tests", "-v"],
                    cwd=str(sandbox_repo),
                    env={"PATH": "/usr/bin:/bin:/usr/local/bin", "PYTHONDONTWRITEBYTECODE": "1"},
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
            self._git("checkout", "main")
            return proc.returncode, proc.stdout, proc.stderr, git_diff

    def merge_branch_to_main(self, branch_name: str, ticket_key: str, approver: str) -> str:
        """Human-approved merge of feature branch into protected main."""
        with self._lock:
            self._git("checkout", "main")
            self._git(
                "merge",
                "--no-ff",
                branch_name,
                "-m",
                f"Merge PR for {ticket_key} (approved by {approver})",
            )
            return self._git("rev-parse", "--short", "HEAD").stdout.strip()
