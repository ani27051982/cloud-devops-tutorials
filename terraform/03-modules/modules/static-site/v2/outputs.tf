# Module static-site/v2: outputs. v1's outputs are kept with the same meaning; index_path is new.
# Author: Animesh Kumar Dubey

output "site_id" {
  description = "site_name plus four random hex characters; stable while site_name does not change."
  value       = "${var.site_name}-${random_id.suffix.hex}"
}

output "page_paths" {
  description = "Page name => file path (the index is not included)."
  value       = { for name, f in local_file.page : name => f.filename }
}

output "page_count" {
  description = "Number of pages written, without the index."
  value       = length(local_file.page)
}

output "index_path" {
  description = "Path of the generated index.html."
  value       = local_file.index.filename
}
