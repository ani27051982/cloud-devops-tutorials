# Lesson 04 (app): inputs shared by every configuration of this lesson.
# Author: Animesh Kumar Dubey

variable "region" {
  description = "AWS region name (Moto accepts any real region)."
  type        = string
  default     = "us-east-1"

  validation {
    condition     = can(regex("^[a-z]{2}-[a-z]+-[0-9]$", var.region))
    error_message = "region must look like us-east-1."
  }
}

variable "aws_endpoint" {
  description = "Moto's URL. make moto-up starts it on http://localhost:5000; the tests use a random port."
  type        = string
  default     = "http://localhost:5000"

  validation {
    condition     = can(regex("^https?://", var.aws_endpoint))
    error_message = "aws_endpoint must be an http(s) URL."
  }
}

variable "state_bucket" {
  description = "Bucket that holds the network configuration's state (read with terraform_remote_state)."
  type        = string
  default     = "cdt-tfstate"

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9.-]{2,62}$", var.state_bucket))
    error_message = "state_bucket must be a valid S3 bucket name."
  }
}

variable "apply_delay_seconds" {
  description = "How long the slow step sleeps, to keep the state lock held long enough to see it."
  type        = number
  default     = 0

  validation {
    condition     = var.apply_delay_seconds >= 0 && var.apply_delay_seconds <= 300
    error_message = "apply_delay_seconds must be between 0 and 300."
  }
}
