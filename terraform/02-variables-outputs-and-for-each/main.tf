# Lesson 02: locals, count versus for_each (the index-shift problem), sensitive values, dynamic blocks.
# Author: Animesh Kumar Dubey

locals {
  name = "orders-${var.environment}"

  # One place for labels every resource gets; callers can add or override keys.
  common_labels = merge({
    "app"         = "orders"
    "environment" = var.environment
    "managed-by"  = "terraform"
  }, var.extra_labels)

  # for_each needs a map (or a set of strings); the keys become the instance addresses.
  users_by_name = { for u in var.users : u => { home = "/home/${u}" } }
}

# count: instances are addressed by position. Remove "bob" from the middle and "carol"
# moves from index 2 to index 1, so Terraform replaces [1] and destroys [2].
resource "local_file" "by_count" {
  count    = length(var.users)
  filename = "${path.module}/out/count/${count.index}.txt"
  content  = var.users[count.index]
}

# for_each: instances are addressed by key. Remove "bob" and only ["bob"] is destroyed.
resource "local_file" "by_each" {
  for_each = local.users_by_name
  filename = "${path.module}/out/each/${each.key}.txt"
  content  = each.value.home
}

# The content is sensitive: the plan shows "(sensitive value)", the state still holds it.
resource "local_sensitive_file" "token" {
  filename        = "${path.module}/out/token.txt"
  content         = var.api_token
  file_permission = "0600"
}

# count as an on/off switch, and dynamic blocks generated from a list and a map.
resource "docker_container" "orders" {
  count = var.enable_container ? 1 : 0
  name  = local.name
  image = "orders:dev"
  env   = ["APP_VERSION=${var.environment}", "GREETING=orders-${var.environment}"]

  dynamic "ports" {
    for_each = var.container_ports
    content {
      internal = ports.value.internal
      external = ports.value.external
    }
  }

  dynamic "labels" {
    for_each = local.common_labels
    content {
      label = labels.key
      value = labels.value
    }
  }
}
