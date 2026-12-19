mock_provider "google" {
  mock_data "google_project" {
    defaults = {
      number = "1234567890"
    }
  }
}
mock_provider "google-beta" {}

variables {
  project_id = "runner-test-project"
}

run "bootstrap" {
  command = plan

  assert {
    condition     = length(google_cloud_run_v2_service.gateway) == 0 && length(google_cloud_scheduler_job.idle) == 0
    error_message = "Do not deploy the gateway before its image and secret exist."
  }

  assert {
    condition     = !google_storage_bucket.models.force_destroy && google_storage_bucket.models.public_access_prevention == "enforced"
    error_message = "Protect the private model cache from implicit deletion."
  }
}

run "gateway" {
  command = plan

  variables {
    image = "us-west4-docker.pkg.dev/runner-test-project/runner-tpu/gateway:test"
    model = "alternate-model"
  }

  assert {
    condition     = output.url == "https://runner-tpu-1234567890.us-west4.run.app" && google_cloud_scheduler_job.idle[0].http_target[0].uri == "${output.url}/internal/tick"
    error_message = "The scheduler must target the deterministic service URL."
  }

  assert {
    condition     = one([for e in google_cloud_run_v2_service.gateway[0].template[0].containers[0].env : e.value if e.name == "MODEL"]) == "alternate-model"
    error_message = "Forward the selected model to the gateway."
  }

  assert {
    condition     = one(google_compute_firewall.proxy.source_ranges) == "10.82.1.0/24" && one(google_compute_firewall.proxy.allow).ports == tolist(["8081"])
    error_message = "Expose only the worker proxy to the dedicated gateway subnet."
  }
}
