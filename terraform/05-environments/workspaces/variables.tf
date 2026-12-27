# Lesson 05 (workspaces): every per-environment value comes from env/<workspace>.tfvars.
# Author: Animesh Kumar Dubey

variable "environment" {
  description = "Must equal the selected workspace."
  type        = string

  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "environment must be dev or prod."
  }

  # The guard in main.tf is a precondition, and `terraform destroy` does not evaluate those.
  # A variable validation runs for plan, apply and destroy.
  validation {
    condition     = var.environment == terraform.workspace
    error_message = "Workspace \"${terraform.workspace}\" does not match environment \"${var.environment}\" from the tfvars file."
  }
}

variable "replicas" {
  description = "Number of instances."
  type        = number

  validation {
    condition     = var.replicas >= 1 && var.replicas <= 10
    error_message = "replicas must be from 1 to 10."
  }
}

variable "instance_size" {
  description = "small, medium or large."
  type        = string

  validation {
    condition     = contains(["small", "medium", "large"], var.instance_size)
    error_message = "instance_size must be small, medium or large."
  }
}

variable "log_level" {
  description = "debug, info or warn."
  type        = string

  validation {
    condition     = contains(["debug", "info", "warn"], var.log_level)
    error_message = "log_level must be debug, info or warn."
  }
}
