# Lesson 08 (refactor/v2): the same outputs as v1, read from the new addresses.
# Author: Animesh Kumar Dubey

output "pet_name" {
  description = "Random name; must survive the refactor unchanged."
  value       = random_pet.service_name.id
}

output "config_files" {
  description = "Config file paths."
  value       = sort([for f in local_file.config : f.filename])
}
