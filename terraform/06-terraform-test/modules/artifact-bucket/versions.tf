# Lesson 06 module artifact-bucket: provider floor; callers (and terraform test) choose the exact version.
# Author: Animesh Kumar Dubey

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 6.0, < 7.0"
    }
  }
}
