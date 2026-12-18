# Lesson 01: the Terraform and provider versions this configuration is tested with.
# Author: Animesh Kumar Dubey
#
# Root configurations pin providers exactly: this repository commits no .terraform.lock.hcl
# (see ../README.md), so the version constraint is the only thing that makes `init` repeatable.

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    local = {
      source  = "hashicorp/local"
      version = "2.5.3"
    }
    random = {
      source  = "hashicorp/random"
      version = "3.7.2"
    }
  }
}
