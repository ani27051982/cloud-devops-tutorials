# Lesson 01: outputs, read back by the tests with `terraform output -json`.
# Author: Animesh Kumar Dubey

output "server_name" {
  description = "Generated server name, for example orders-quick-heron."
  value       = random_pet.server.id
}

output "build_id" {
  description = "Eight hex characters that identify this build."
  value       = random_id.build.hex
}

output "inventory_path" {
  description = "Path of the inventory file, relative to the working directory."
  value       = local_file.inventory.filename
}
