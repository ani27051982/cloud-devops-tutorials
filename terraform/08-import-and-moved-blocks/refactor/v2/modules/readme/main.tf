# Module readme: writes one README file. Extracted from refactor/v1's local_file.readme.
# Author: Animesh Kumar Dubey

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    local = {
      source  = "hashicorp/local"
      version = ">= 2.5, < 3.0"
    }
  }
}

variable "filename" {
  description = "Path of the README; the caller passes the same path v1 used so nothing is rewritten."
  type        = string

  validation {
    condition     = length(var.filename) > 0
    error_message = "filename must not be empty."
  }
}

variable "service" {
  description = "Service name written into the README."
  type        = string

  validation {
    condition     = length(var.service) > 0
    error_message = "service must not be empty."
  }
}

resource "local_file" "this" {
  filename = var.filename
  content  = "Service ${var.service}\n"
}

output "path" {
  description = "Path of the README."
  value       = local_file.this.filename
}
