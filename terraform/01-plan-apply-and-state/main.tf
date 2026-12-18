# Lesson 01: three resources, two of them random, so every apply has something to remember.
# Author: Animesh Kumar Dubey
#
# random_pet and random_id exist only in the state file: the state is the only place their
# values live. local_file writes a real file whose content depends on both, so the plan
# shows "(known after apply)" for it until the random values exist.

resource "random_pet" "server" {
  prefix = var.name_prefix
  length = 2
}

resource "random_id" "build" {
  byte_length = 4
}

resource "local_file" "inventory" {
  filename        = "${path.module}/out/inventory.json"
  file_permission = "0644"
  content = jsonencode({
    environment = var.environment
    server      = random_pet.server.id
    build       = random_id.build.hex
  })
}
