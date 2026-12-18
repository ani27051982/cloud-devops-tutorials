# Module static-site/v2: one HTML file per page, a generated index, and a random site id.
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
  content         = "<h1>${each.value.title}</h1><p>${each.value.body}</p>"
  file_permission = "0644"
}

# New in v2: an index that links every page (map iteration is in key order, so it is stable).
resource "local_file" "index" {
  filename        = "${var.output_dir}/${var.site_name}/index.html"
  content         = "<ul>${join("", [for name, p in var.pages : "<li><a href='${name}.html'>${p.title}</a></li>"])}</ul>"
  file_permission = "0644"
}
