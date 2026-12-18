# Module static-site/v1: one HTML file per page and a random site id.
# Author: Animesh Kumar Dubey

resource "random_id" "suffix" {
  byte_length = 2
  keepers = {
    site_name = var.site_name
  }
}

resource "local_file" "page" {
  for_each        = var.pages
  filename        = "${var.output_dir}/${var.site_name}/${each.key}.html"
  content         = "<h1>${each.key}</h1><p>${each.value}</p>"
  file_permission = "0644"
}
