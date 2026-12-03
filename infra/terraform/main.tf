terraform {
  required_version = ">= 1.6.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.0.0"
    }
    random = {
      source  = "hashicorp/random"
      version = ">= 3.6.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

data "google_project" "current" {
  project_id = var.project_id
}

locals {
  required_apis = toset([
    "run.googleapis.com",
    "pubsub.googleapis.com",
    "cloudbuild.googleapis.com",
    "artifactregistry.googleapis.com",
    "aiplatform.googleapis.com",
    "secretmanager.googleapis.com",
    "iam.googleapis.com",
  ])
  pubsub_service_agent = "service-${data.google_project.current.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
}

resource "google_project_service" "apis" {
  for_each           = local.required_apis
  service            = each.value
  disable_on_destroy = false
}

resource "google_service_account" "runtime" {
  account_id   = "coding-agent-runtime-sa"
  display_name = "Autonomous Coding Agent Runtime SA"
  depends_on   = [google_project_service.apis]
}

resource "google_service_account" "pubsub_invoker" {
  account_id   = "pubsub-invoker-sa"
  display_name = "Pub/Sub Push Invoker SA"
  depends_on   = [google_project_service.apis]
}

resource "google_project_iam_member" "runtime_roles" {
  for_each = toset([
    "roles/aiplatform.user",
    "roles/pubsub.publisher",
    "roles/cloudbuild.builds.editor",
    "roles/secretmanager.secretAccessor",
    "roles/logging.logWriter",
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.runtime.email}"
}

resource "google_artifact_registry_repository" "docker_repo" {
  location      = var.region
  repository_id = "coding-agent-repo"
  format        = "DOCKER"
  description   = "Container images for Autonomous AI Coding Agent Control Plane"
  depends_on    = [google_project_service.apis]
}

resource "google_artifact_registry_repository" "python_allowlist" {
  location      = var.region
  repository_id = "approved-python-deps"
  format        = "PYTHON"
  description   = "Trusted Python dependency allowlist (anti-typosquatting)"
  depends_on    = [google_project_service.apis]
}

resource "random_id" "hmac_secret" {
  byte_length = 32
}

resource "google_secret_manager_secret" "jira_hmac" {
  secret_id = "jira-webhook-hmac-secret"
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "jira_hmac_v1" {
  secret      = google_secret_manager_secret.jira_hmac.id
  secret_data = random_id.hmac_secret.hex
}

resource "google_pubsub_topic" "jobs" {
  name       = "dev-agent-jobs"
  depends_on = [google_project_service.apis]
}

resource "google_pubsub_topic" "jobs_dlq" {
  name       = "dev-agent-jobs-dlq"
  depends_on = [google_project_service.apis]
}

resource "google_pubsub_subscription" "jobs_dlq_sub" {
  name  = "dev-agent-jobs-dlq-sub"
  topic = google_pubsub_topic.jobs_dlq.id
}

resource "google_cloud_run_v2_service" "control_plane" {
  name     = "coding-agent-control-plane"
  location = var.region

  template {
    service_account = google_service_account.runtime.email
    timeout         = "600s"

    scaling {
      min_instance_count = 0
      max_instance_count = 5
    }

    containers {
      image = var.image_uri
      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
      }
      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }
      env {
        name  = "GCP_REGION"
        value = var.region
      }
      env {
        name  = "GOOGLE_CLOUD_LOCATION"
        value = var.gemini_location
      }
      env {
        name  = "GOOGLE_GENAI_USE_ENTERPRISE"
        value = "True"
      }
      env {
        name  = "EXECUTION_MODE"
        value = "hybrid"
      }
      env {
        name  = "SLA_TRACK"
        value = var.sla_track
      }
      env {
        name  = "PUBSUB_TOPIC"
        value = google_pubsub_topic.jobs.name
      }
      env {
        name = "JIRA_WEBHOOK_SECRET"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.jira_hmac.secret_id
            version = "latest"
          }
        }
      }
    }
  }

  depends_on = [google_secret_manager_secret_version.jira_hmac_v1]
}

resource "google_cloud_run_v2_service_iam_member" "pubsub_invoker" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.control_plane.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.pubsub_invoker.email}"
}

resource "google_pubsub_topic_iam_member" "dlq_publisher" {
  topic  = google_pubsub_topic.jobs_dlq.name
  role   = "roles/pubsub.publisher"
  member = "serviceAccount:${local.pubsub_service_agent}"
}

resource "google_pubsub_subscription" "jobs_push" {
  name                 = "dev-agent-jobs-push"
  topic                = google_pubsub_topic.jobs.id
  ack_deadline_seconds = 600

  push_config {
    push_endpoint = "${google_cloud_run_v2_service.control_plane.uri}/pubsub/push"
    oidc_token {
      service_account_email = google_service_account.pubsub_invoker.email
    }
  }

  dead_letter_policy {
    dead_letter_topic     = google_pubsub_topic.jobs_dlq.id
    max_delivery_attempts = 5
  }

  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "120s"
  }

  depends_on = [google_cloud_run_v2_service_iam_member.pubsub_invoker]
}
