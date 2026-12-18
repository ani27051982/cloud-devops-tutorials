# Lesson 08 (import): what Terraform now manages.
# Author: Animesh Kumar Dubey

output "legacy_volume" {
  description = "Name of the adopted volume."
  value       = docker_volume.legacy.name
}

output "extra_volumes" {
  description = "Adopted extra volumes, key => name."
  value       = { for k, v in docker_volume.extra : k => v.name }
}

output "shard" {
  description = "The imported shard number (unchanged by the import)."
  value       = random_integer.shard.result
}
