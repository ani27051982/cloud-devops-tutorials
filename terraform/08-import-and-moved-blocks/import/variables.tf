# Lesson 08 (import): names of things that already exist outside Terraform.
# Author: Animesh Kumar Dubey

variable "legacy_volume_name" {
  description = "Docker volume created by hand (docker volume create) that Terraform adopts."
  type        = string
  default     = "cdt-legacy-data"

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9_.-]{1,62}$", var.legacy_volume_name))
    error_message = "legacy_volume_name must be a valid Docker volume name (lower case, 2-63 characters)."
  }
}

variable "extra_volumes" {
  description = "More hand-made volumes to adopt, key => volume name (imported with for_each)."
  type        = map(string)
  default     = {}

  validation {
    condition     = alltrue([for v in values(var.extra_volumes) : can(regex("^[a-z0-9][a-z0-9_.-]{1,62}$", v))])
    error_message = "every extra volume must be a valid Docker volume name."
  }
}

variable "legacy_shard" {
  description = "Shard number a script once picked at random (1-50); imported so it never changes."
  type        = number
  default     = 15

  validation {
    condition     = var.legacy_shard >= 1 && var.legacy_shard <= 50 && floor(var.legacy_shard) == var.legacy_shard
    error_message = "legacy_shard must be a whole number from 1 to 50."
  }
}
