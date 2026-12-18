# Module static-site/v1: outputs, the module's public interface.
# Author: Animesh Kumar Dubey

output "site_id" {
  description = "site_name plus four random hex characters; stable while site_name does not change."
  value       = "${var.site_name}-${random_id.suffix.hex}"
}

output "page_paths" {
  description = "Page name => file path."
  value       = { for name, f in local_file.page : name => f.filename }
}

output "page_count" {
  description = "Number of pages written."
  value       = length(local_file.page)
}
