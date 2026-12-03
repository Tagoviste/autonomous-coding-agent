variable "project_id" {
  type        = string
  description = "Target Google Cloud Project ID"
}

variable "region" {
  type        = string
  default     = "us-central1"
  description = "Cloud Run and Artifact Registry region"
}

variable "gemini_location" {
  type        = string
  default     = "global"
  description = "Gemini 4 endpoint location (global, us, eu, europe-west2, asia-southeast1)"
}

variable "sla_track" {
  type        = string
  default     = "short-term"
  description = "short-term (hydrogen/neon/carbon) or long-term (3.8-flash/argon)"
}

variable "image_uri" {
  type        = string
  description = "Container image URI built via infra/cloudbuild.deploy.yaml"
}
