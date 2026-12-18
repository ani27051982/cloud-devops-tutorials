# Lesson 02: outputs, including a sensitive one and splat/for expressions over count and for_each.
# Author: Animesh Kumar Dubey

output "count_files" {
  description = "Files created with count, in index order."
  value       = [for f in local_file.by_count : f.filename]
}

output "each_files" {
  description = "Files created with for_each, keyed by user name."
  value       = { for user, f in local_file.by_each : user => f.filename }
}

output "token_file" {
  description = "Path of the 0600 token file."
  value       = local_sensitive_file.token.filename
}

output "api_token" {
  description = "The token itself; `terraform output -json` reveals it, the plan does not."
  value       = var.api_token
  sensitive   = true
}

output "container_name" {
  description = "Name of the orders container, or null when enable_container is false."
  value       = one(docker_container.orders[*].name)
}
