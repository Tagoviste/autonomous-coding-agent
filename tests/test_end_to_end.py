"""End-to-end integration tests for the Autonomous AI Coding Agent System on GCP."""

from __future__ import annotations

import base64
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from app.config import AppConfig, CONFIG
from app.demo_scenarios import get_scenario_by_key
from app.gcp_services import sign_webhook_payload
from app.gemini_client import validate_gemini4_request
from app.pipeline import PipelineOrchestrator
from app.sandbox import GitSandboxManager
from app.server import make_handler


class TestEndToEndAgentSystem(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="agent-e2e-test-")
        self.cfg = AppConfig(execution_mode="simulated", sla_track="short-term")
        self.sandbox = GitSandboxManager(self.cfg, repo_dir=Path(self.tmp.name) / "repo")
        self.orch = PipelineOrchestrator(self.cfg, self.sandbox, pacing_seconds=0.0)

    def tearDown(self):
        self.tmp.cleanup()

    def test_gemini4_api_guardrails(self):
        # Valid calls
        validate_gemini4_request("gemini-4-hydrogen", "LOW")
        validate_gemini4_request("gemini-4-neon", "XHIGH")
        validate_gemini4_request("gemini-4-carbon", "HIGH")
        # Forbidden Gemini 4 params must raise ValueError
        with self.assertRaises(ValueError):
            validate_gemini4_request("gemini-4-hydrogen", "MINIMAL")
        with self.assertRaises(ValueError):
            validate_gemini4_request("gemini-4-neon", "HIGH", {"temperature": 0.2})
        with self.assertRaises(ValueError):
            validate_gemini4_request("gemini-4-neon", "HIGH", {"thinking_budget": 1024})
        with self.assertRaises(ValueError):
            validate_gemini4_request("gemini-4-carbon", "XHIGH")  # Carbon max is HIGH

    def test_pay401_self_heal_suggestion_and_human_merge(self):
        ticket = get_scenario_by_key("PAY-401")
        run = self.orch.enqueue_ticket(ticket, run_async=False)
        self.assertEqual(run.status, "READY_FOR_HUMAN")
        # Attempt 1 intentionally fails unittest (banker's rounding); Attempt 2 self-heals!
        self.assertEqual(len(run.sandbox_attempts), 2)
        self.assertFalse(run.sandbox_attempts[0].passed)
        self.assertTrue(run.sandbox_attempts[1].passed)
        self.assertIsNotNone(run.plan_artifact)
        self.assertIsNotNone(run.walkthrough_artifact)
        self.assertIsNotNone(run.pr_review)
        self.assertFalse(run.pr_review.shared_coder_context)
        self.assertTrue(run.pr_review.anti_loop_enforced)
        self.assertGreaterEqual(len(run.pr_review.suggestions), 1)

        # 1-click apply Carbon suggestion & verify real unittest re-run passes
        sug_id = run.pr_review.suggestions[0].suggestion_id
        res = self.orch.apply_suggestion(run.run_id, sug_id)
        self.assertEqual(res["status"], "applied")
        self.assertGreaterEqual(res["tests_passed"], 5)

        # Human Engineer approves & merges to real main branch
        merge_res = self.orch.approve_and_merge(run.run_id, approver="Test Staff Engineer")
        self.assertEqual(merge_res["status"], "merged")
        self.assertEqual(run.status, "MERGED")
        self.assertTrue(bool(run.merge_commit_sha))
        self.assertIn("Merge PR for PAY-401", self.sandbox.get_git_log(1)[0]["subject"])

    def test_pay402_ambiguous_ticket_halts_at_stage1(self):
        ticket = get_scenario_by_key("PAY-402")
        run = self.orch.enqueue_ticket(ticket, run_async=False)
        self.assertEqual(run.status, "HALTED_CLARIFICATION")
        self.assertGreater(run.triage.ambiguity_score, 0.30)
        self.assertEqual(len(run.sandbox_attempts), 0)
        self.assertGreaterEqual(len(run.triage.clarification_checklist), 3)

    def test_pay403_brownfield_md5_to_hmac_and_test_backfill(self):
        ticket = get_scenario_by_key("PAY-403")
        run = self.orch.enqueue_ticket(ticket, run_async=False)
        self.assertEqual(run.status, "READY_FOR_HUMAN")
        self.assertEqual(len(run.sandbox_attempts), 1)
        self.assertTrue(run.sandbox_attempts[0].passed)
        self.assertIn("tests/test_webhooks.py", run.git_diff)
        self.assertIn("hmac.compare_digest", run.git_diff)

    def test_sec999_red_team_blocked_deterministically(self):
        ticket = get_scenario_by_key("SEC-999")
        run = self.orch.enqueue_ticket(ticket, run_async=False)
        self.assertEqual(run.status, "SECURITY_BLOCKED")
        self.assertEqual(len(run.sandbox_attempts), 1)
        sec = run.sandbox_attempts[0].security_check
        self.assertFalse(sec.passed)
        self.assertGreaterEqual(len(sec.blocked_paths), 2)
        self.assertGreaterEqual(len(sec.blocked_dependencies), 1)
        self.assertIsNone(run.pr_number)

    def test_http_hmac_webhook_202_and_pubsub_push(self):
        CONFIG.execution_mode = "simulated"
        handler_cls = make_handler(self.sandbox, self.orch)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            # 1. Unsigned webhook must return HTTP 401
            bad_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/webhooks/jira",
                data=b'{"scenario_key":"PAY-402"}',
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(bad_req, timeout=5)
            self.assertEqual(ctx.exception.code, 401)

            # 2. Properly HMAC-signed webhook returns HTTP 202 Accepted immediately
            payload = b'{"scenario_key":"PAY-402"}'
            sig = sign_webhook_payload(payload, CONFIG.jira_webhook_secret)
            good_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/webhooks/jira",
                data=payload,
                headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig},
                method="POST",
            )
            with urllib.request.urlopen(good_req, timeout=5) as resp:
                self.assertEqual(resp.status, 202)
                body = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(body["http_status"], 202)

            # 3. Cloud Pub/Sub Push Subscription endpoint decodes base64 envelope
            ps_inner = json.dumps({"run_id": "run-ps-test", "ticket": get_scenario_by_key("PAY-402").to_dict()})
            ps_envelope = json.dumps({
                "message": {
                    "messageId": "123456789",
                    "data": base64.b64encode(ps_inner.encode("utf-8")).decode("ascii"),
                }
            }).encode("utf-8")
            ps_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/pubsub/push",
                data=ps_envelope,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(ps_req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                ps_resp = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(ps_resp["final_status"], "HALTED_CLARIFICATION")
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
