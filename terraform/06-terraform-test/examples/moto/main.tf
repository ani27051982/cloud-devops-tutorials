# Lesson 06 example: the module, for real, against the emulator.
# Author: Animesh Kumar Dubey

module "artifacts" {
  source = "../../modules/artifact-bucket"

  name               = "orders-artifacts"
  environment        = var.environment
  versioning_enabled = var.versioning_enabled
  force_destroy      = true
  tags = {
    owner = "payments"
  }
}

output "bucket_arn" {
  description = "ARN as Moto reports it (compare with the mocked value in tests/unit.tftest.hcl)."
  value       = module.artifacts.bucket_arn
}

output "versioning_status" {
  description = "Enabled or Suspended, read back from Moto."
  value       = module.artifacts.versioning_status
}

output "account_id" {
  description = "Moto's default account id."
  value       = module.artifacts.account_id
}
