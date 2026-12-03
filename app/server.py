"""Zero-dependency HTTP/SSE Server for Local Preview AND Google Cloud Run.

Exposes:
  - GET  /                                       Interactive Google Cloudstyle Control Plane UI
  - GET  /healthz                                Cloud Run healthcheck & GCP runtime telemetry
  - GET  /api/config, POST /api/config           Inspect / update hybrid mode & Gemini 4 SLA track
  - GET  /api/scenarios                          Curated Jira demo tickets
  - GET  /api/runs, GET /api/runs/<id>           List / inspect pipeline runs
  - GET  /api/runs/<id>/stream                   Live Server-Sent Events (SSE) stream
  - POST /api/trigger                            UI helper: signs payload server-side & invokes Ingress
  - POST /webhooks/jira                          Production HMAC-SHA256 verified webhook -> HTTP 202
  - POST /pubsub/push                            Real GCP Cloud Pub/Sub Push Subscription endpoint
  - POST /api/runs/<id>/suggestions/<sid>/apply  1-click apply gemini-4-carbon PR suggestion
  - POST /api/runs/<id>/merge                    Human Engineer Approve & real `git merge` to main
  - GET  /api/repo/log, POST /api/repo/reset     Inspect git log / reset demo repo cleanly
"""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import queue
import time
from urllib.parse import urlparse

from app.config import CONFIG
from app.demo_scenarios import DEMO_SCENARIOS, get_scenario_by_key
from app.gcp_services import (
    decode_pubsub_push_envelope,
    get_gcp_environment_status,
    sign_webhook_payload,
    verify_webhook_hmac,
)
from app.models import JiraTicket
from app.pipeline import PipelineOrchestrator
from app.sandbox import GitSandboxManager

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app_components(pacing_seconds: float = 0.45) -> tuple[GitSandboxManager, PipelineOrchestrator]:
    sandbox = GitSandboxManager(CONFIG)
    orchestrator = PipelineOrchestrator(CONFIG, sandbox, pacing_seconds=pacing_seconds)
    return sandbox, orchestrator


def make_handler(sandbox: GitSandboxManager, orchestrator: PipelineOrchestrator):
    class ControlPlaneHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            # Compact structured stdout logging for Cloud Logging
            print(f"[http] {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}", flush=True)

        def _send_json(self, payload: dict | list, status: int = 200) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_html(self, html_bytes: bytes, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html_bytes)))
            self.end_headers()
            self.wfile.write(html_bytes)

        def _read_body(self) -> bytes:
            length = int(self.headers.get("Content-Length", "0"))
            return self.rfile.read(length) if length > 0 else b""

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path in ("/", "/index.html"):
                html_path = STATIC_DIR / "index.html"
                if not html_path.exists():
                    self._send_json({"error": "UI missing"}, 404)
                    return
                self._send_html(html_path.read_bytes())
                return

            if path == "/healthz":
                self._send_json({
                    "status": "ok",
                    "gcp": get_gcp_environment_status(CONFIG),
                    "config": CONFIG.to_public_dict(),
                })
                return

            if path == "/api/config":
                self._send_json({
                    "config": CONFIG.to_public_dict(),
                    "gcp": get_gcp_environment_status(CONFIG),
                })
                return

            if path == "/api/scenarios":
                self._send_json([s.to_dict() for s in DEMO_SCENARIOS])
                return

            if path == "/api/runs":
                self._send_json(orchestrator.list_runs())
                return

            if path == "/api/repo/log":
                self._send_json({"commits": sandbox.get_git_log(12)})
                return

            if path.startswith("/api/runs/") and path.endswith("/stream"):
                run_id = path.split("/")[3]
                run = orchestrator.get_run(run_id)
                if not run:
                    self._send_json({"error": "Run not found"}, 404)
                    return
                self._handle_sse(run_id)
                return

            if path.startswith("/api/runs/"):
                run_id = path.split("/")[3]
                run = orchestrator.get_run(run_id)
                if not run:
                    self._send_json({"error": "Run not found"}, 404)
                    return
                self._send_json(run.to_dict())
                return

            self._send_json({"error": f"Not found: {path}"}, 404)

        def _handle_sse(self, run_id: str) -> None:
            q = orchestrator.subscribe(run_id)
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            try:
                run = orchestrator.get_run(run_id)
                if run:
                    init_msg = f"data: {json.dumps({'run': run.to_dict()})}\n\n".encode("utf-8")
                    self.wfile.write(init_msg)
                    self.wfile.flush()
                terminal = {"HALTED_CLARIFICATION", "SECURITY_BLOCKED", "READY_FOR_HUMAN", "MERGED", "FAILED"}
                while True:
                    try:
                        item = q.get(timeout=15.0)
                        chunk = f"data: {json.dumps(item)}\n\n".encode("utf-8")
                        self.wfile.write(chunk)
                        self.wfile.flush()
                        if item["run"]["status"] in terminal:
                            break
                    except queue.Empty:
                        self.wfile.write(b": keep-alive\n\n")
                        self.wfile.flush()
                        cur = orchestrator.get_run(run_id)
                        if cur and cur.status in terminal:
                            break
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                orchestrator.unsubscribe(run_id, q)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            raw_body = self._read_body()
            start = time.monotonic()

            try:
                body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            except json.JSONDecodeError:
                self._send_json({"error": "Invalid JSON body"}, 400)
                return

            # 1. Runtime configuration update
            if path == "/api/config":
                if "execution_mode" in body and body["execution_mode"] in ("hybrid", "live", "simulated"):
                    CONFIG.execution_mode = body["execution_mode"]
                if "sla_track" in body and body["sla_track"] in ("short-term", "long-term"):
                    CONFIG.sla_track = body["sla_track"]
                if "gcp_project_id" in body and isinstance(body["gcp_project_id"], str):
                    CONFIG.gcp_project_id = body["gcp_project_id"].strip()
                self._send_json({"config": CONFIG.to_public_dict(), "gcp": get_gcp_environment_status(CONFIG)})
                return

            # 2. Production Jira Webhook Ingress (strict HMAC-SHA256 verification -> HTTP 202 Accepted)
            if path == "/webhooks/jira":
                sig = self.headers.get("X-Hub-Signature-256", "")
                if not verify_webhook_hmac(raw_body, sig, CONFIG.jira_webhook_secret):
                    self._send_json({"error": "Invalid or missing X-Hub-Signature-256 HMAC signature"}, 401)
                    return
                ticket = self._ticket_from_payload(body)
                latency_ms = max(6, int((time.monotonic() - start) * 1000))
                run = orchestrator.enqueue_ticket(ticket, hmac_verified=True, ingress_latency_ms=latency_ms)
                self._send_json(
                    {
                        "status": "accepted",
                        "http_status": 202,
                        "run_id": run.run_id,
                        "pubsub_message_id": run.pubsub_message_id,
                        "ticket_key": ticket.key,
                    },
                    status=202,
                )
                return

            # 3. UI Control Plane Trigger (signs payload server-side with HMAC & exercises the exact same Ingress path)
            if path == "/api/trigger":
                ticket = self._ticket_from_payload(body)
                signed_raw = json.dumps(ticket.to_dict()).encode("utf-8")
                sig = sign_webhook_payload(signed_raw, CONFIG.jira_webhook_secret)
                verified = verify_webhook_hmac(signed_raw, sig, CONFIG.jira_webhook_secret)
                latency_ms = max(8, int((time.monotonic() - start) * 1000))
                run = orchestrator.enqueue_ticket(ticket, hmac_verified=verified, ingress_latency_ms=latency_ms)
                self._send_json(
                    {
                        "status": "accepted",
                        "http_status": 202,
                        "run_id": run.run_id,
                        "pubsub_message_id": run.pubsub_message_id,
                        "hmac_signature_preview": f"{sig[:22]}...",
                        "run": run.to_dict(),
                    },
                    status=202,
                )
                return

            # 4. Real Google Cloud Pub/Sub Push Subscription endpoint
            if path == "/pubsub/push":
                try:
                    envelope = decode_pubsub_push_envelope(body)
                    payload = envelope["payload"]
                    run = orchestrator.handle_pubsub_push(payload["run_id"], payload["ticket"])
                    self._send_json({"status": "processed", "run_id": run.run_id, "final_status": run.status}, 200)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, 400)
                return

            # 5. One-click Apply gemini-4-carbon PR Suggestion
            if path.startswith("/api/runs/") and "/suggestions/" in path and path.endswith("/apply"):
                parts = path.split("/")
                run_id, sug_id = parts[3], parts[5]
                try:
                    res = orchestrator.apply_suggestion(run_id, sug_id)
                    self._send_json(res, 200)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, 400)
                return

            # 6. Human Engineer Approve & Merge to main
            if path.startswith("/api/runs/") and path.endswith("/merge"):
                run_id = path.split("/")[3]
                approver = body.get("approver", "Senior Staff Engineer")
                try:
                    res = orchestrator.approve_and_merge(run_id, approver=approver)
                    self._send_json(res, 200)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, 400)
                return

            # 7. Reset Demo Git Repository cleanly
            if path == "/api/repo/reset":
                res = sandbox.reset_repo()
                self._send_json(res, 200)
                return

            self._send_json({"error": f"Not found: {path}"}, 404)

        def _ticket_from_payload(self, body: dict) -> JiraTicket:
            if "scenario_key" in body:
                found = get_scenario_by_key(body["scenario_key"])
                if found:
                    return found
            return JiraTicket(
                key=body.get("key", f"PAY-{int(time.time()) % 900 + 100}"),
                summary=body.get("summary", "Custom Jira ticket"),
                description=body.get("description", ""),
                acceptance_criteria=body.get("acceptance_criteria", []),
                reporter=body.get("reporter", "demo.engineer"),
                labels=body.get("labels", ["agent-ready"]),
                component=body.get("component", "cymbal-billing-service"),
                attachments=body.get("attachments", []),
                priority=body.get("priority", "P1 - High"),
                category=body.get("category", "Custom Ticket"),
            )

    return ControlPlaneHandler


def main() -> None:
    sandbox, orchestrator = create_app_components(pacing_seconds=0.45)
    handler_cls = make_handler(sandbox, orchestrator)
    server = ThreadingHTTPServer(("0.0.0.0", CONFIG.port), handler_cls)
    print(
        f"Autonomous AI Coding Agent Control Plane listening on http://0.0.0.0:{CONFIG.port} "
        f"(mode={CONFIG.execution_mode}, sla={CONFIG.sla_track})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
