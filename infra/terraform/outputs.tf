output "control_plane_url" {
  value       = google_cloud_run_v2_service.control_plane.uri
  description = "Cloud Run Control Plane & Jira Webhook Ingress URL"
}

output "pubsub_topic" {
  value = google_pubsub_topic.jobs.name
}

output "artifact_registry_python_allowlist" {
  value = "${var.region}-python.pkg.dev/${var.project_id}/${google_artifact_registry_repository.python_allowlist.repository_id}"
}
