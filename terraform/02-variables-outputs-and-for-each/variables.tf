# Lesson 02: inputs with types, validation, optional object attributes and one sensitive value.
# Author: Animesh Kumar Dubey

variable "environment" {
  description = "Environment name; becomes part of the container name and its labels."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of dev, staging, prod."
  }
}

variable "users" {
  description = "User names that each get a file, once with count and once with for_each."
  type        = list(string)
  default     = ["alice", "bob", "carol"]

  validation {
    condition     = length(var.users) == length(distinct(var.users))
    error_message = "users must not contain duplicates (for_each keys must be unique)."
  }

  validation {
    condition     = alltrue([for u in var.users : can(regex("^[a-z][a-z0-9-]{0,30}$", u))])
    error_message = "every user must be lower-case letters, digits or '-', starting with a letter."
  }
}

variable "api_token" {
  description = "Token written to a 0600 file. Sensitive: hidden in plan output, still clear text in state."
  type        = string
  sensitive   = true

  validation {
    condition     = length(var.api_token) >= 16
    error_message = "api_token must be at least 16 characters."
  }
}

variable "enable_container" {
  description = "Run the orders container (count = 1) or not (count = 0)."
  type        = bool
  default     = true
}

variable "container_ports" {
  description = "Ports to publish; external is optional (Docker picks a free host port when it is null)."
  type = list(object({
    internal = number
    external = optional(number)
  }))
  default = [{ internal = 8080 }]

  validation {
    condition     = alltrue([for p in var.container_ports : p.internal >= 1 && p.internal <= 65535])
    error_message = "every internal port must be between 1 and 65535."
  }
}

variable "extra_labels" {
  description = "Extra container labels, merged over the common ones."
  type        = map(string)
  default     = { team = "payments" }

  validation {
    condition     = alltrue([for k in keys(var.extra_labels) : can(regex("^[a-z][a-z0-9.-]*$", k))])
    error_message = "label keys must be lower-case letters, digits, '.' or '-'."
  }
}
