# Module naming/v1: one naming convention for every resource, as a pure function (no resources).
# Author: Animesh Kumar Dubey

terraform {
  required_version = ">= 1.11, < 2.0"
}

variable "org" {
  description = "Organisation prefix, for example acme."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,9}$", var.org))
    error_message = "org must be 2-10 lower-case letters or digits."
  }
}

variable "environment" {
  description = "Environment: dev, staging or prod."
  type        = string

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of dev, staging, prod."
  }
}

variable "app" {
  description = "Application or component name."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,20}$", var.app))
    error_message = "app must be 2-21 lower-case letters, digits or '-'."
  }
}

locals {
  name = "${var.org}-${var.environment}-${var.app}"
}

output "name" {
  description = "org-environment-app, at most 34 characters."
  value       = local.name
}

output "labels" {
  description = "Labels every resource of this app should carry."
  value = {
    org         = var.org
    environment = var.environment
    app         = var.app
  }
}
