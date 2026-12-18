variable "project_id" {
  type        = string
  description = "GCP project with billing and the Compute Engine API enabled."
}

variable "region" {
  type    = string
  default = "us-central1"
}

variable "zone" {
  type        = string
  default     = ""
  description = "A zone offering C4. Defaults to zone a in the selected region."
}

variable "name" {
  type    = string
  default = "model-runner"
  validation {
    condition     = can(regex("^[a-z]([a-z0-9-]{0,48}[a-z0-9])?$", var.name))
    error_message = "Use up to 50 lowercase letters, digits and internal hyphens, starting with a letter."
  }
}

variable "instance_type" {
  type    = string
  default = "c4-highmem-8"
  validation {
    condition     = can(regex("^c4-(highmem|standard|highcpu)-(2|4|8)$", var.instance_type))
    error_message = "Select a C4 CPU VM with 2, 4 or 8 vCPUs."
  }
}

variable "disk_gb" {
  type    = number
  default = 200
  validation {
    condition     = var.disk_gb >= 40 && floor(var.disk_gb) == var.disk_gb
    error_message = "Supply a whole number of GiB, at least 40 for the OS and model cache."
  }
}

variable "ssh_public_key" {
  type = string
  validation {
    condition     = can(regex("^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521)) [A-Za-z0-9+/=]+( [^\\r\\n]*)?$", trimspace(var.ssh_public_key)))
    error_message = "Supply one OpenSSH public key."
  }
}

variable "client_cidr" {
  type = string
  validation {
    condition     = can(cidrnetmask(var.client_cidr)) && !endswith(var.client_cidr, "/0")
    error_message = "Use a restricted IPv4 CIDR for SSH and optional HTTPS."
  }
}

variable "gateway" {
  type    = bool
  default = false
}
