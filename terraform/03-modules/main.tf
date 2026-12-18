# Lesson 03: composition. One naming module (for_each), static-site v2 used twice, v1 once.
# Author: Animesh Kumar Dubey

locals {
  out = "${path.root}/out"
}

# The same module, three instances: module.name["blog"], ["docs"], ["wiki"].
module "name" {
  source   = "./modules/naming/v1"
  for_each = toset(["blog", "docs", "wiki"])

  org         = var.org
  environment = var.environment
  app         = each.key
}

# static-site v2, consumed twice with different inputs. Each instance has its own resources
# and state addresses (module.blog.local_file.page["about"], module.docs...).
module "blog" {
  source = "./modules/static-site/v2"

  site_name  = module.name["blog"].name
  output_dir = local.out
  pages = {
    about = { title = "About", body = "Who we are." }
    posts = { title = "Posts", body = "Release notes." }
  }
}

module "docs" {
  source = "./modules/static-site/v2"

  site_name  = module.name["docs"].name
  output_dir = local.out
  pages = {
    install = { title = "Install", body = "Run make init." }
    usage   = { title = "Usage", body = "Run make apply." }
  }
}

# Still on v1: pinned by its path until someone upgrades it on purpose (see README).
module "wiki" {
  source = "./modules/static-site/v1"

  site_name  = module.name["wiki"].name
  output_dir = local.out
  pages = {
    faq  = "Questions."
    home = "Wiki home."
  }
}
