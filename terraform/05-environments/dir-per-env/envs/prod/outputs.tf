# Lesson 05 (dir-per-env, prod): outputs.
# Author: Animesh Kumar Dubey

output "instance_names" {
  description = "Instance names in prod."
  value       = module.service.instance_names
}

output "summary_path" {
  description = "Summary file of prod."
  value       = module.service.summary_path
}
