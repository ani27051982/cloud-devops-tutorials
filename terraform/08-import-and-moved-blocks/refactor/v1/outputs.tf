# Lesson 08 (refactor/v1): outputs, kept identical in v2.
# Author: Animesh Kumar Dubey

output "pet_name" {
  description = "Random name; must survive the refactor unchanged."
  value       = random_pet.name.id
}

output "config_files" {
  description = "Config file paths."
  value       = sort([for f in local_file.config : f.filename])
}
