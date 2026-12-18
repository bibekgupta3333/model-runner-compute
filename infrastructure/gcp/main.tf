locals {
  zone = var.zone != "" ? var.zone : "${var.region}-a"
}

resource "google_compute_network" "runner" {
  name                    = "${var.name}-vpc"
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "runner" {
  name          = "${var.name}-subnet"
  network       = google_compute_network.runner.id
  ip_cidr_range = "10.86.0.0/24"
}

resource "google_compute_firewall" "client" {
  name          = "${var.name}-client"
  network       = google_compute_network.runner.id
  source_ranges = [var.client_cidr]
  target_tags   = [var.name]

  allow {
    protocol = "tcp"
    ports    = var.gateway ? ["22", "8443"] : ["22"]
  }
}

# Retain the address across stop/start so the IP certificate remains valid.
resource "google_compute_address" "runner" {
  name = "${var.name}-ipv4"
}

resource "google_compute_instance" "runner" {
  name         = var.name
  machine_type = var.instance_type
  zone         = local.zone
  tags         = [var.name]
  labels       = { project = "model-runner-compute", managed_by = "terraform" }

  # No instance service account. The SSH bootstrap uses public image registries.
  metadata = {
    block-project-ssh-keys = "TRUE"
    ssh-keys               = "ubuntu:${trimspace(var.ssh_public_key)}"
  }

  boot_disk {
    auto_delete = true
    initialize_params {
      image            = "projects/ubuntu-os-cloud/global/images/family/ubuntu-2404-lts-amd64"
      type             = "hyperdisk-balanced"
      size             = var.disk_gb
      provisioned_iops = 6000
      # Quoted disk allocation. A 12-vCPU N4 can use up to 480 MiB/s.
      provisioned_throughput = 890
    }
  }

  network_interface {
    subnetwork = google_compute_subnetwork.runner.id
    nic_type   = "GVNIC"
    access_config {
      nat_ip = google_compute_address.runner.address
    }
  }

  lifecycle {
    precondition {
      condition     = startswith(local.zone, "${var.region}-")
      error_message = "Choose a zone in the configured region."
    }
  }
}

output "public_ip" {
  value = google_compute_address.runner.address
}

output "instance_id" {
  value = google_compute_instance.runner.name
}

output "ssh_user" {
  value = "ubuntu"
}

output "zone" {
  value = local.zone
}
