# Lesson 10: OpenTofu state and plan encryption. Terraform ignores *.tofu files, so this file
# changes nothing for Terraform and everything for OpenTofu.
# Author: Animesh Kumar Dubey
#
# The passphrase comes from TF_VAR_state_passphrase (OpenTofu 1.8+ evaluates variables this early).
# Lose it and the state is unreadable: store it in a secret manager, not in the repository.

variable "state_passphrase" {
  description = "Passphrase the PBKDF2 key provider derives the AES-GCM key from (at least 16 characters)."
  type        = string
  sensitive   = true

  validation {
    condition     = length(var.state_passphrase) >= 16
    error_message = "state_passphrase must be at least 16 characters."
  }
}

terraform {
  encryption {
    key_provider "pbkdf2" "main" {
      passphrase = var.state_passphrase
    }

    method "aes_gcm" "main" {
      keys = key_provider.pbkdf2.main
    }

    # enforced = true: refuse to write an unencrypted state or plan, even by mistake.
    state {
      method   = method.aes_gcm.main
      enforced = true
    }

    plan {
      method   = method.aes_gcm.main
      enforced = true
    }
  }
}
