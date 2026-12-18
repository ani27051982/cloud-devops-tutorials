# Lesson 05 module "service": outputs.
# Author: Animesh Kumar Dubey

output "instance_names" {
  description = "Generated instance names, one per replica."
  value       = random_pet.instance[*].id
}

output "summary_path" {
  description = "Path of the summary file."
  value       = local_file.summary.filename
}
