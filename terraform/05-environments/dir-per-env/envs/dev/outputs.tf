# Lesson 05 (dir-per-env, dev): outputs.
# Author: Animesh Kumar Dubey

output "instance_names" {
  description = "Instance names in dev."
  value       = module.service.instance_names
}

output "summary_path" {
  description = "Summary file of dev."
  value       = module.service.summary_path
}
