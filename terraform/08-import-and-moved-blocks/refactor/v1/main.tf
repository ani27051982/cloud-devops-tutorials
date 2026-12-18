# Lesson 08 (refactor/v1): the "before" layout: a vague name, count by position, everything at the root.
# Author: Animesh Kumar Dubey

resource "random_pet" "name" {
  length = 2
}

resource "local_file" "config" {
  count    = length(var.colours)
  filename = "${path.module}/out/config-${var.colours[count.index]}.txt"
  content  = "colour=${var.colours[count.index]}\n"
}

resource "local_file" "readme" {
  filename = "${path.module}/out/README.txt"
  content  = "Service ${var.service}\n"
}

# v2 stops managing this file but must not delete it.
resource "local_file" "legacy_note" {
  filename = "${path.module}/out/legacy-note.txt"
  content  = "Managed by v1. v2 forgets it; the file stays.\n"
}
