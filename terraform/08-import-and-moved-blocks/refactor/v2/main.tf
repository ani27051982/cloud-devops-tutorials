# Lesson 08 (refactor/v2): the "after" layout: a clear name, for_each by key, the README in a module.
# Author: Animesh Kumar Dubey
#
# Attribute values are exactly v1's, so with the moved blocks in refactor.tf the plan only
# renames addresses. Without them Terraform would destroy every v1 object and create new ones.

resource "random_pet" "service_name" {
  length = 2
}

resource "local_file" "config" {
  for_each = toset(var.colours)
  filename = "${path.module}/out/config-${each.key}.txt"
  content  = "colour=${each.key}\n"
}

module "docs" {
  source   = "./modules/readme"
  filename = "${path.module}/out/README.txt"
  service  = var.service
}
