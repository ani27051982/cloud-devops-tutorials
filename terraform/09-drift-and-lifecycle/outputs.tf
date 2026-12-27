# Lesson 09: outputs.
# Author: Animesh Kumar Dubey

output "container_name" {
  description = "Name of the running container (changes with app_version and config_version)."
  value       = docker_container.orders.name
}

output "volume_name" {
  description = "Name of the protected volume."
  value       = docker_volume.data.name
}

output "config_file" {
  description = "Path of the fully managed config file."
  value       = local_file.rendered_config.filename
}
