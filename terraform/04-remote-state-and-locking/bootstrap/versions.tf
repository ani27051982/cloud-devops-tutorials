# Lesson 04 (bootstrap): Terraform and provider versions. 1.11+ for the S3 backend's native lock file.
# Author: Animesh Kumar Dubey

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "6.8.0"
    }
  }
}
