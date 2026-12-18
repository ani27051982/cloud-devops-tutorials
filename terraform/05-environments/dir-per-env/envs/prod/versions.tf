# Lesson 05 (dir-per-env, prod): exact provider pins. Every environment folder must pin the same versions.
# Author: Animesh Kumar Dubey
#
# State: the default local backend, so this folder has its own terraform.tfstate. In a team
# this would be backend "s3" with key = "service/prod/terraform.tfstate" (lesson 04).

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
