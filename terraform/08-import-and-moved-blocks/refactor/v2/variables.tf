# Lesson 08 (refactor/v2): inputs (identical in v1 and v2: the refactor changes addresses, not values).
# Author: Animesh Kumar Dubey

variable "service" {
  description = "Service name written into the README."
  type        = string
  default     = "orders"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,30}$", var.service))
    error_message = "service must be lower-case letters, digits or '-'."
  }
}

variable "colours" {
  description = "Deployment colours; one config file each. The moved blocks in v2 assume the default order."
  type        = list(string)
  default     = ["blue", "green"]

  validation {
    condition     = length(var.colours) == length(distinct(var.colours))
    error_message = "colours must be unique (they become for_each keys in v2)."
  }
}
