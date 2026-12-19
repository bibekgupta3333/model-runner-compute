resource "google_service_account" "sa" {
  for_each   = toset(["gateway", "caller", "worker"])
  account_id = "${var.name}-${each.key}"
  depends_on = [google_project_service.api]
}

locals {
  gateway = "serviceAccount:${google_service_account.sa["gateway"].email}"
}

# Cloud TPU uses node permissions for both nodes and queued resources.
resource "google_project_iam_custom_role" "controller" {
  role_id = "${replace(var.name, "-", "_")}_controller"
  title   = "${var.name} TPU lifecycle"
  project = var.project_id
  permissions = [
    "tpu.nodes.create", "tpu.nodes.delete", "tpu.nodes.get", "tpu.nodes.list", "tpu.nodes.update",
    "tpu.operations.get", "tpu.locations.get", "serviceusage.services.use"
  ]
  depends_on = [google_project_service.api]
}

resource "google_project_iam_member" "controller" {
  project = var.project_id
  role    = google_project_iam_custom_role.controller.name
  member  = local.gateway
}

resource "google_project_iam_member" "state" {
  project = var.project_id
  role    = "roles/datastore.user"
  member  = local.gateway
  condition {
    title      = "${var.name}-state"
    expression = "resource.name == 'projects/${var.project_id}/databases/${google_firestore_database.state.name}'"
  }
}

resource "google_service_account_iam_member" "act_as" {
  for_each           = toset(["caller", "worker"])
  service_account_id = google_service_account.sa[each.key].name
  role               = "roles/iam.serviceAccountUser"
  member             = local.gateway
}

resource "google_secret_manager_secret_iam_member" "token" {
  secret_id = google_secret_manager_secret.api.id
  role      = "roles/secretmanager.secretAccessor"
  member    = local.gateway
}

resource "google_cloud_tasks_queue_iam_member" "enqueue" {
  name     = google_cloud_tasks_queue.work.name
  location = var.region
  role     = "roles/cloudtasks.enqueuer"
  member   = local.gateway
}

resource "google_storage_bucket_iam_member" "cache" {
  for_each = toset(["roles/storage.objectViewer", "roles/storage.objectCreator"])
  bucket   = google_storage_bucket.models.name
  role     = each.key
  member   = "serviceAccount:${google_service_account.sa["worker"].email}"
}

resource "google_project_iam_member" "telemetry" {
  for_each = toset(["roles/logging.logWriter", "roles/monitoring.metricWriter"])
  project  = var.project_id
  role     = each.key
  member   = "serviceAccount:${google_service_account.sa["worker"].email}"
}
