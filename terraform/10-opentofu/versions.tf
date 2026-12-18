# Lesson 10: versions accepted by both Terraform (1.17.3) and OpenTofu (1.13.5); exact provider pins.
# Author: Animesh Kumar Dubey
#
# Terraform reads hashicorp/local from registry.terraform.io, OpenTofu from registry.opentofu.org:
# the same provider source code, two registries, two sets of checksums.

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
