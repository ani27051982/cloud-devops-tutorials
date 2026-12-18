# Lesson 03: outputs composed from the module outputs.
# Author: Animesh Kumar Dubey

output "site_ids" {
  description = "Site id per site; each module instance has its own random suffix."
  value = {
    blog = module.blog.site_id
    docs = module.docs.site_id
    wiki = module.wiki.site_id
  }
}

output "page_counts" {
  description = "Pages per site (v2 sites also have an index, not counted)."
  value = {
    blog = module.blog.page_count
    docs = module.docs.page_count
    wiki = module.wiki.page_count
  }
}

output "index_paths" {
  description = "index.html per v2 site."
  value = {
    blog = module.blog.index_path
    docs = module.docs.index_path
  }
}

output "names" {
  description = "Names produced by the naming module."
  value       = { for app, m in module.name : app => m.name }
}
