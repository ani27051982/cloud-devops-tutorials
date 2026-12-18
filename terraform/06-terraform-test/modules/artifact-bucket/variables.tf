# Lesson 06 module artifact-bucket: inputs. Every rule here has a test in tests/validation.tftest.hcl.
# Author: Animesh Kumar Dubey

variable "name" {
  description = "Bucket name prefix; the environment is appended (orders-artifacts -> orders-artifacts-dev)."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{1,50}[a-z0-9]$", var.name))
    error_message = "name must be 3-52 characters: lower-case letters, digits and '-', not starting or ending with '-'."
  }
}

variable "environment" {
  description = "dev, staging or prod."
  type        = string

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of dev, staging, prod."
  }
}

variable "tags" {
  description = "Tags for the bucket; must include owner."
  type        = map(string)

  validation {
    condition     = contains(keys(var.tags), "owner")
    error_message = "tags must include an owner."
  }
}

variable "versioning_enabled" {
  description = "Keep every object version (required in prod, by a precondition)."
  type        = bool
  default     = true
}

variable "force_destroy" {
  description = "Allow destroy to delete a bucket that still has objects (examples and tests only)."
  type        = bool
  default     = false
}
