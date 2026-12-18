# Lesson 08 (import): Terraform and provider versions (exact pins: no lock file is committed).
# Author: Animesh Kumar Dubey

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    docker = {
      source  = "kreuzwerker/docker"
      version = "3.6.2"
    }
    random = {
      source  = "hashicorp/random"
      version = "3.7.2"
    }
  }
}

# Talks to the local Docker daemon (DOCKER_HOST or /var/run/docker.sock).
provider "docker" {}
