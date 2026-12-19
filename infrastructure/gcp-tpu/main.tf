data "google_project" "this" {
  project_id = var.project_id
}

locals {
  enabled = var.image != ""
  url     = "https://${var.name}-${data.google_project.this.number}.${var.region}.run.app"
  tpu_tag = "${var.name}-worker"
}

resource "google_project_service" "api" {
  for_each = toset([
    "artifactregistry", "cloudresourcemanager", "cloudscheduler", "cloudtasks",
    "compute", "firestore", "iam", "logging", "monitoring", "run", "secretmanager", "storage", "tpu"
  ])
  project            = var.project_id
  service            = "${each.key}.googleapis.com"
  disable_on_destroy = false
}

# Ensure service agents exist before the first workload, including on a new project.
resource "google_project_service_identity" "agent" {
  provider = google-beta
  for_each = toset(["tpu", "run", "cloudtasks", "cloudscheduler"])
  project  = var.project_id
  service  = google_project_service.api[each.key].service
}

resource "google_artifact_registry_repository" "images" {
  location      = var.region
  repository_id = var.name
  format        = "DOCKER"
  depends_on    = [google_project_service.api]
}

# The Mac deployer supplies a version outside Terraform to keep the token out of state.
resource "google_secret_manager_secret" "api" {
  secret_id = "${var.name}-token"
  replication {
    auto {}
  }
  depends_on = [google_project_service.api]
}

resource "google_storage_bucket" "models" {
  name                        = "${var.project_id}-${var.name}-models"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false
  soft_delete_policy {
    retention_duration_seconds = 0
  }
  depends_on = [google_project_service.api]
}

resource "google_firestore_database" "state" {
  project         = var.project_id
  name            = var.name
  location_id     = var.region
  type            = "FIRESTORE_NATIVE"
  deletion_policy = "DELETE"
  depends_on      = [google_project_service.api]
}

resource "google_cloud_tasks_queue" "work" {
  name     = var.name
  location = var.region
  rate_limits {
    max_concurrent_dispatches = 1
    max_dispatches_per_second = 1
  }
  retry_config {
    max_attempts  = 5
    min_backoff   = "10s"
    max_backoff   = "60s"
    max_doublings = 3
  }
  depends_on = [google_project_service.api]
}

resource "google_compute_network" "private" {
  name                    = var.name
  auto_create_subnetworks = false
  depends_on              = [google_project_service.api]
}

resource "google_compute_subnetwork" "private" {
  name                     = var.name
  region                   = var.region
  network                  = google_compute_network.private.id
  ip_cidr_range            = "10.82.0.0/24"
  private_ip_google_access = true
  lifecycle {
    precondition {
      condition     = startswith(var.zone, "${var.region}-")
      error_message = "The TPU zone must belong to the gateway region."
    }
  }
}

resource "google_compute_firewall" "proxy" {
  name          = "${var.name}-proxy"
  network       = google_compute_network.private.id
  source_ranges = [google_compute_subnetwork.gateway.ip_cidr_range]
  target_tags   = [local.tpu_tag]
  allow {
    protocol = "tcp"
    ports    = ["8081"]
  }
}
