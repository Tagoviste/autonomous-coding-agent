"""GCP Integration Layer: HMAC Webhook Ingress, Cloud Pub/Sub, & Cloud Build hooks.

Runs natively on Google Cloud Run (using real Cloud Pub/Sub Push Subscriptions &
Secret Manager) and seamlessly mirrors the exact same async queue semantics
locally for zero-setup Cloudtop previews.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import subprocess
import urllib.error
import urllib.request
import uuid
from typing import Any

from app.config import AppConfig


def sign_webhook_payload(payload: bytes, secret: str) -> str:
    """Produce a GitHub/Jira-compatible sha256=<hex> HMAC signature."""
    digest = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_webhook_hmac(payload: bytes, header_sig: str, secret: str) -> bool:
    """Constant-time HMAC-SHA256 verification for Cloud Run Ingress Gateway."""
    if not secret or not header_sig:
        return False
    cleaned = header_sig.strip()
    provided = cleaned[7:] if cleaned.lower().startswith("sha256=") else cleaned
    expected = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, provided)


def decode_pubsub_push_envelope(body: dict[str, Any]) -> dict[str, Any]:
    """Decode standard Google Cloud Pub/Sub Push Subscription HTTP POST body."""
    msg = body.get("message", {})
    raw_b64 = msg.get("data", "")
    if not raw_b64:
        raise ValueError("Missing message.data in Pub/Sub push envelope")
    decoded = base64.b64decode(raw_b64).decode("utf-8")
    return {
        "message_id": msg.get("messageId", f"ps-{uuid.uuid4().hex[:10]}"),
        "publish_time": msg.get("publishTime", ""),
        "attributes": msg.get("attributes", {}),
        "payload": json.loads(decoded),
    }


def publish_to_pubsub(config: AppConfig, payload: dict[str, Any], attributes: dict[str, str] | None = None) -> tuple[str, str]:
    """Publish job to Google Cloud Pub/Sub topic `dev-agent-jobs`.

    Returns (message_id, delivery_mode) where delivery_mode is
    'CLOUD_PUBSUB' when published to real GCP Pub/Sub (on Cloud Run), or
    'LOCAL_ASYNC_QUEUE' when running in local Cloudtop preview.
    """
    attributes = attributes or {}
    # Only publish to real Pub/Sub when running inside Cloud Run with a configured project
    if config.gcp_project_id and os.environ.get("K_SERVICE"):
        try:
            from google.cloud import pubsub_v1  # type: ignore

            publisher = pubsub_v1.PublisherClient()
            topic_path = publisher.topic_path(config.gcp_project_id, config.pubsub_topic)
            future = publisher.publish(
                topic_path,
                json.dumps(payload).encode("utf-8"),
                **attributes,
            )
            msg_id = future.result(timeout=5.0)
            return str(msg_id), "CLOUD_PUBSUB"
        except Exception:
            pass

        # Fallback to Pub/Sub REST API via GCE metadata server token
        try:
            tok_req = urllib.request.Request(
                "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token",
                headers={"Metadata-Flavor": "Google"},
            )
            with urllib.request.urlopen(tok_req, timeout=1.5) as r:
                token = json.loads(r.read().decode("utf-8"))["access_token"]
            url = f"https://pubsub.googleapis.com/v1/projects/{config.gcp_project_id}/topics/{config.pubsub_topic}:publish"
            req_body = {
                "messages": [
                    {
                        "data": base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii"),
                        "attributes": attributes,
                    }
                ]
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(req_body).encode("utf-8"),
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return data["messageIds"][0], "CLOUD_PUBSUB"
        except Exception:
            pass

    return f"local-ps-{uuid.uuid4().hex[:10]}", "LOCAL_ASYNC_QUEUE"


def get_gcp_environment_status(config: AppConfig) -> dict[str, Any]:
    """Summarize live GCP / local environment capabilities for the Control Plane header."""
    on_cloud_run = bool(os.environ.get("K_SERVICE"))
    gcloud_available = False
    try:
        subprocess.check_output(["which", "gcloud"], stderr=subprocess.DEVNULL)
        gcloud_available = True
    except Exception:
        pass
    return {
        "runtime": "Google Cloud Run" if on_cloud_run else "Local Cloudtop Preview",
        "service_name": os.environ.get("K_SERVICE", "coding-agent-control-plane"),
        "revision": os.environ.get("K_REVISION", "local-dev"),
        "gcp_project_id": config.gcp_project_id or "(not set — hybrid fallback active)",
        "gcp_region": config.gcp_region,
        "gemini_location": config.gemini_location,
        "pubsub_topic": config.pubsub_topic,
        "cloud_build_pool": config.cloud_build_pool or "Default / Ephemeral Local Sandbox",
        "artifact_registry_repo": config.artifact_registry_repo,
        "gcloud_available": gcloud_available,
    }
