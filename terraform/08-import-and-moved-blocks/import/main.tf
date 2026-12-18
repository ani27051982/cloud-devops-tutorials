# Lesson 08 (import): adopt existing objects with import blocks, planned and reviewed like any change.
# Author: Animesh Kumar Dubey
#
# The resource blocks describe the objects exactly as they exist, so the import plan shows
# "will be imported" and nothing else: no create, no replace, no destroy.

resource "docker_volume" "legacy" {
  name = var.legacy_volume_name
}

import {
  to = docker_volume.legacy
  id = var.legacy_volume_name # a docker volume's import id is its name
}

# for_each on an import block (Terraform 1.7+): one import per hand-made volume.
resource "docker_volume" "extra" {
  for_each = var.extra_volumes
  name     = each.value
}

import {
  for_each = var.extra_volumes
  to       = docker_volume.extra[each.key]
  id       = each.value
}

# random_integer imports "result,min,max"; min and max below must match the id.
resource "random_integer" "shard" {
  min = 1
  max = 50
}

import {
  to = random_integer.shard
  id = "${var.legacy_shard},1,50"
}
