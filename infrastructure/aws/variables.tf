variable "zone" {
  type    = string
  default = ""
}

variable "name" {
  type    = string
  default = "model-runner"
}

variable "region" {
  type    = string
  default = "us-east-2"
}

variable "instance_type" {
  type    = string
  default = "r8i.2xlarge"
  validation {
    condition     = var.instance_type == "r8i.2xlarge"
    error_message = "AWS requires r8i.2xlarge (8 vCPUs, 64 GiB RAM)."
  }
}

variable "disk_gb" {
  type    = number
  default = 200
  validation {
    condition     = var.disk_gb >= 20 && floor(var.disk_gb) == var.disk_gb
    error_message = "Use a root volume of at least 20 GiB."
  }
}

variable "gateway" {
  type    = bool
  default = false
}

variable "public_gateway" {
  type        = bool
  default     = false
  description = "Allow all IPv4 clients on the authenticated HTTPS port when the gateway is enabled."
}

variable "spot" {
  type    = bool
  default = false
}

variable "ssh_public_key" {
  type = string
}

variable "client_cidr" {
  type = string
  validation {
    condition     = can(cidrnetmask(var.client_cidr)) && endswith(var.client_cidr, "/32")
    error_message = "Provide a single trusted IPv4 client address with /32."
  }
}

variable "acme_http" {
  type        = bool
  default     = false
  description = "Allow Certbot HTTP-01 validation on port 80 for a public gateway."
}
