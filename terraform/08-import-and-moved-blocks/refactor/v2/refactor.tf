# Lesson 08 (refactor/v2): moved and removed blocks: the refactor as reviewable code.
# Author: Animesh Kumar Dubey
#
# Keep these in a released module for at least one version so every caller's state moves; in a
# root configuration they can go once every state has been applied.

moved {
  from = random_pet.name
  to   = random_pet.service_name
}

# count -> for_each: positions become keys (assumes the default colours order).
moved {
  from = local_file.config[0]
  to   = local_file.config["blue"]
}

moved {
  from = local_file.config[1]
  to   = local_file.config["green"]
}

# Into a child module.
moved {
  from = local_file.readme
  to   = module.docs.local_file.this
}

# Stop managing without destroying (Terraform 1.7+). The file stays on disk.
removed {
  from = local_file.legacy_note

  lifecycle {
    destroy = false
  }
}
