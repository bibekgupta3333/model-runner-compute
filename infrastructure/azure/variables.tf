variable "name" {
  type    = string
  default = "model-runner"
  validation {
    condition     = can(regex("^[A-Za-z][A-Za-z0-9-]{0,61}[A-Za-z0-9]$", var.name))
    error_message = "Use 2–63 letters, digits or internal hyphens starting with a letter."
  }
}

variable "region" {
  type    = string
  default = "eastus"
}

variable "ssh_public_key" {
  type = string
  validation {
    condition     = can(regex("^ssh-(ed25519|rsa) [A-Za-z0-9+/=]+( |$)", trimspace(var.ssh_public_key)))
    error_message = "Provide an OpenSSH Ed25519 or RSA public key."
  }
}

variable "client_cidr" {
  type = string
  validation {
    condition     = can(cidrnetmask(var.client_cidr)) && can(regex("/([1-9]|[12][0-9]|3[0-2])$", var.client_cidr))
    error_message = "Supply a restricted IPv4 CIDR, preferably a workstation /32."
  }
}

variable "gateway" {
  type    = bool
  default = false
}

variable "instance_type" {
  type    = string
  default = "Standard_E8s_v6"
  validation {
    condition     = contains(["Standard_E2s_v6", "Standard_E4s_v6", "Standard_E8s_v6"], var.instance_type)
    error_message = "Select Standard_E2s_v6, Standard_E4s_v6 or Standard_E8s_v6 within the host limits."
  }
}

variable "disk_gb" {
  type    = number
  default = 200
  validation {
    condition     = var.disk_gb >= 32 && var.disk_gb <= 4095 && floor(var.disk_gb) == var.disk_gb
    error_message = "Choose an integer OS disk size from 32 to 4095 GiB."
  }
}
