mock_provider "google" {}

variables {
  project_id     = "runner-test-project"
  client_cidr    = "192.0.2.1/32"
  ssh_public_key = "ssh-ed25519 AAAA test"
}

run "n4_profile" {
  command = plan

  assert {
    condition     = google_compute_instance.runner.machine_type == "n4-custom-12-256000-ext"
    error_message = "Expected the 12 vCPU extended-memory N4."
  }

  assert {
    condition = (
      google_compute_instance.runner.boot_disk[0].initialize_params[0].type == "hyperdisk-balanced" &&
      google_compute_instance.runner.boot_disk[0].initialize_params[0].size == 500 &&
      google_compute_instance.runner.boot_disk[0].initialize_params[0].provisioned_iops == 6000 &&
      google_compute_instance.runner.boot_disk[0].initialize_params[0].provisioned_throughput == 890
    )
    error_message = "Hyperdisk settings differ from the quoted profile."
  }
}

run "reject_other_sizes" {
  command = plan
  variables {
    instance_type = "c4-highmem-8"
    disk_gb       = 200
  }
  expect_failures = [var.instance_type, var.disk_gb]
}
