# Lesson 10: inputs shared by both tools. The passphrase variable lives in encryption.tofu (OpenTofu only).
# Author: Animesh Kumar Dubey

variable "environment" {
  description = "Environment name; becomes part of the report."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of dev, staging, prod."
  }
}
