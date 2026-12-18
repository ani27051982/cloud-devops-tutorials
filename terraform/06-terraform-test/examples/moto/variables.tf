# Lesson 06 example: inputs.
# Author: Animesh Kumar Dubey

variable "aws_endpoint" {
  description = "Moto's URL."
  type        = string
  default     = "http://localhost:5000"

  validation {
    condition     = can(regex("^https?://", var.aws_endpoint))
    error_message = "aws_endpoint must be an http(s) URL."
  }
}

variable "environment" {
  description = "dev, staging or prod."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of dev, staging, prod."
  }
}

variable "versioning_enabled" {
  description = "Passed through to the module."
  type        = bool
  default     = true
}
