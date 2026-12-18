# Lesson 03: root inputs, passed down to the modules.
# Author: Animesh Kumar Dubey

variable "org" {
  description = "Organisation prefix for every name."
  type        = string
  default     = "acme"

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,9}$", var.org))
    error_message = "org must be 2-10 lower-case letters or digits."
  }
}

variable "environment" {
  description = "Environment: dev, staging or prod."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of dev, staging, prod."
  }
}
