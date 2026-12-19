resource "google_compute_subnetwork" "gateway" {
  name                     = "${var.name}-gateway"
  region                   = var.region
  network                  = google_compute_network.private.id
  ip_cidr_range            = "10.82.1.0/24"
  private_ip_google_access = true
}

resource "google_cloud_run_v2_service" "gateway" {
  count               = local.enabled ? 1 : 0
  name                = var.name
  location            = var.region
  deletion_protection = false
  # FastAPI verifies the bearer token and, separately, Google-signed internal OIDC.
  invoker_iam_disabled = true
  ingress              = "INGRESS_TRAFFIC_ALL"
  template {
    service_account                  = google_service_account.sa["gateway"].email
    timeout                          = "900s"
    max_instance_request_concurrency = 16
    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }
    vpc_access {
      egress = "PRIVATE_RANGES_ONLY"
      network_interfaces {
        network    = google_compute_network.private.name
        subnetwork = google_compute_subnetwork.gateway.name
      }
    }
    containers {
      image = var.image
      dynamic "env" {
        for_each = merge(var.extra_env, {
          PROJECT_ID          = var.project_id
          PROJECT_NUMBER      = data.google_project.this.number
          REGION              = var.region
          ZONE                = var.zone
          STACK_NAME          = var.name
          MODEL               = var.model
          IDLE_MINUTES        = tostring(var.idle_minutes)
          MAX_MINUTES         = tostring(var.max_minutes)
          PROVISIONING        = var.provisioning
          SERVICE_URL         = local.url
          DATABASE            = google_firestore_database.state.name
          BUCKET              = google_storage_bucket.models.name
          QUEUE               = google_cloud_tasks_queue.work.name
          CALLER_EMAIL        = google_service_account.sa["caller"].email
          TPU_SERVICE_ACCOUNT = google_service_account.sa["worker"].email
          NETWORK             = google_compute_network.private.name
          SUBNETWORK          = google_compute_subnetwork.private.name
          TPU_TAG             = local.tpu_tag
        })
        content {
          name  = env.key
          value = env.value
        }
      }
      # Keep worker and compiler cache credentials independent of client key rotations.
      env {
        name = "WORKER_SECRET"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.api.secret_id
            version = "1"
          }
        }
      }
      env {
        name = "API_TOKEN"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.api.secret_id
            version = "latest"
          }
        }
      }
    }
  }
  depends_on = [
    google_project_service_identity.agent, google_project_iam_member.controller,
    google_project_iam_member.state, google_service_account_iam_member.act_as,
    google_secret_manager_secret_iam_member.token, google_cloud_tasks_queue_iam_member.enqueue,
    google_storage_bucket_iam_member.cache, google_compute_firewall.proxy,
    google_artifact_registry_repository.images
  ]
}

resource "google_cloud_scheduler_job" "idle" {
  count            = local.enabled ? 1 : 0
  name             = "${var.name}-idle"
  region           = var.region
  schedule         = "* * * * *"
  attempt_deadline = "55s"
  http_target {
    uri         = "${local.url}/internal/tick"
    http_method = "POST"
    oidc_token {
      service_account_email = google_service_account.sa["caller"].email
      audience              = local.url
    }
  }
  depends_on = [google_cloud_run_v2_service.gateway]
}
