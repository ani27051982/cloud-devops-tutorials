# Lesson 05 module "service": what may differ between environments, and the rules every one must meet.
# Author: Animesh Kumar Dubey

variable "environment" {
  description = "dev or prod."
  type        = string

  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "environment must be dev or prod."
  }
}

variable "replicas" {
  description = "Number of instances (1-10; prod needs at least 2)."
  type        = number

  validation {
    condition     = var.replicas >= 1 && var.replicas <= 10 && floor(var.replicas) == var.replicas
    error_message = "replicas must be a whole number from 1 to 10."
  }

  # Cross-variable validation (Terraform 1.9+): a rule about prod lives with the input.
  validation {
    condition     = var.environment != "prod" || var.replicas >= 2
    error_message = "prod needs at least 2 replicas."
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
  description = "debug, info or warn; debug is not allowed in prod."
  type        = string

  validation {
    condition     = contains(["debug", "info", "warn"], var.log_level)
    error_message = "log_level must be debug, info or warn."
  }

  validation {
    condition     = !(var.environment == "prod" && var.log_level == "debug")
    error_message = "debug logging is not allowed in prod."
  }
}

variable "output_dir" {
  description = "Folder the environment folder is written to."
  type        = string

  validation {
    condition     = length(var.output_dir) > 0
    error_message = "output_dir must not be empty."
  }
}
