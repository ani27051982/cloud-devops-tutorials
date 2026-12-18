# Lesson 09: inputs. Changing each one exercises a different lifecycle rule.
# Author: Animesh Kumar Dubey

variable "instance" {
  description = "Prefix for every Docker object, so parallel runs do not collide. Changing it would replace the protected volume."
  type        = string
  default     = "lesson09"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,20}$", var.instance))
    error_message = "instance must be 3-21 lower-case letters, digits or '-', starting with a letter."
  }
}

variable "image" {
  description = "Image of the orders service (built by the workflow: docker build -t orders:dev apps/orders/go)."
  type        = string
  default     = "orders:dev"

  validation {
    condition     = length(var.image) > 0
    error_message = "image must not be empty."
  }
}

variable "app_version" {
  description = "Version reported by /version; part of the container name, so a change replaces the container (create_before_destroy)."
  type        = string
  default     = "1.0.0"

  validation {
    condition     = can(regex("^\\d+\\.\\d+\\.\\d+$", var.app_version))
    error_message = "app_version must look like 1.2.3."
  }
}

variable "config_version" {
  description = "Version of the configuration the service reads; a change restarts the container via replace_triggered_by."
  type        = string
  default     = "v1"

  validation {
    condition     = can(regex("^v\\d+$", var.config_version))
    error_message = "config_version must look like v1, v2, ..."
  }
}

variable "motd" {
  description = "Initial message of the day. Operators edit it later, so Terraform ignores changes to it (ignore_changes)."
  type        = string
  default     = "Welcome to orders."

  validation {
    condition     = length(var.motd) <= 200
    error_message = "motd must be at most 200 characters."
  }
}
