# Lesson 10: outputs shared by both tools.
# Author: Animesh Kumar Dubey

output "server_name" {
  description = "Random server name."
  value       = random_pet.server.id
}

output "report_path" {
  description = "Path of the report file."
  value       = local_file.report.filename
}
