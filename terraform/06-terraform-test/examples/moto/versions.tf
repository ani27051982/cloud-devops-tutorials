# Lesson 06 example: a real caller of artifact-bucket, pinned exactly, applied against Moto by the tests.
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
