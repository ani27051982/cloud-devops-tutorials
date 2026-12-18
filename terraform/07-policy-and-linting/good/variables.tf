# Lesson 07 (good): inputs, described, typed and validated.
# Author: Animesh Kumar Dubey

variable "aws_endpoint" {
  description = "Moto's URL (plans never call it, the provider only needs a valid URL)."
  type        = string
  default     = "http://localhost:5000"

  validation {
    condition     = can(regex("^https?://", var.aws_endpoint))
    error_message = "aws_endpoint must be an http(s) URL."
  }
}

variable "ami_id" {
  description = "AMI for the bastion host."
  type        = string
  default     = "ami-0abcdef1234567890"

  validation {
    condition     = can(regex("^ami-[0-9a-f]{8,17}$", var.ami_id))
    error_message = "ami_id must look like ami-0123456789abcdef0."
  }
}

variable "admin_cidr" {
  description = "The only network allowed to reach SSH."
  type        = string
  default     = "10.20.0.0/16"

  validation {
    condition     = can(cidrhost(var.admin_cidr, 0)) && var.admin_cidr != "0.0.0.0/0"
    error_message = "admin_cidr must be a CIDR block and not 0.0.0.0/0."
  }
}
