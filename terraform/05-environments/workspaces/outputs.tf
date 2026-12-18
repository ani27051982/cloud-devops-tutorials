# Lesson 05 (workspaces): outputs.
# Author: Animesh Kumar Dubey

output "workspace" {
  description = "The workspace this state belongs to."
  value       = terraform.workspace
}

output "instance_names" {
  description = "Instance names in this workspace."
  value       = module.service.instance_names
}

output "summary_path" {
  description = "Summary file of this workspace."
  value       = module.service.summary_path
}
