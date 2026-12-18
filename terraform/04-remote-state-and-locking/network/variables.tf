# Lesson 04 (network): inputs shared by every configuration of this lesson.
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

variable "vpc_cidr" {
  description = "CIDR block of the VPC."
  type        = string
  default     = "10.40.0.0/16"

  validation {
    condition     = can(cidrhost(var.vpc_cidr, 0))
    error_message = "vpc_cidr must be a valid IPv4 CIDR block."
  }
}

variable "subnets" {
  description = "Availability zone => subnet CIDR (inside vpc_cidr)."
  type        = map(string)
  default = {
    "us-east-1a" = "10.40.1.0/24"
    "us-east-1b" = "10.40.2.0/24"
  }

  validation {
    condition     = alltrue([for c in values(var.subnets) : can(cidrhost(c, 0))])
    error_message = "every subnet must be a valid IPv4 CIDR block."
  }
}
