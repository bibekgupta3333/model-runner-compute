variable "project_id" {
  type = string
}

variable "name" {
  type    = string
  default = "runner-tpu"
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,19}[a-z0-9]$", var.name))
    error_message = "Use 4–21 lowercase letters, digits and internal hyphens starting with a letter."
  }
}

variable "region" {
  type    = string
  default = "us-west4"
}
variable "zone" {
  type    = string
  default = "us-west4-a"
}

variable "image" {
  description = "Gateway image URI. Leave empty during registry and secret bootstrap."
  type        = string
  default     = ""
}

variable "model" {
  type    = string
  default = "qwen3-coder-30b"
}

variable "idle_minutes" {
  type    = number
  default = 10
  validation {
    condition     = var.idle_minutes >= 1 && floor(var.idle_minutes) == var.idle_minutes
    error_message = "Use a positive whole number of idle minutes."
  }
}

variable "max_minutes" {
  type    = number
  default = 120
  validation {
    condition     = var.max_minutes >= 1 && var.max_minutes <= 10080 && floor(var.max_minutes) == var.max_minutes
    error_message = "Use a whole number of minutes from 1 to 10080."
  }
}

variable "provisioning" {
  type    = string
  default = "flex"
  validation {
    condition     = contains(["flex", "on-demand"], var.provisioning)
    error_message = "Use flex or on-demand."
  }
}

variable "extra_env" {
  description = "Additional non-secret gateway settings."
  type        = map(string)
  default     = {}
  validation {
    condition     = length(setintersection(keys(var.extra_env), ["API_TOKEN", "WORKER_SECRET"])) == 0
    error_message = "Use Secret Manager for the API token."
  }
}
