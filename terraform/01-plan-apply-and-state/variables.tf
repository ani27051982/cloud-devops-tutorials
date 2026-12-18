# Lesson 01: inputs. Each one is described, typed and validated, so a typo fails at plan time.
# Author: Animesh Kumar Dubey

variable "environment" {
  description = "Environment name written into the inventory file."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of dev, staging, prod."
  }
}

variable "name_prefix" {
  description = "Prefix of the generated server name (lower-case letters and digits)."
  type        = string
  default     = "orders"

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,15}$", var.name_prefix))
    error_message = "name_prefix must be 2-16 lower-case letters or digits, starting with a letter."
  }
}
