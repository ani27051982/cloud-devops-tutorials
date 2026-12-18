# Lesson 05 (dir-per-env, prod): same module, prod values, and one prod-only resource.
# Author: Animesh Kumar Dubey

module "service" {
  source = "../../modules/service"

  environment   = "prod"
  replicas      = 3
  instance_size = "large"
  log_level     = "warn"
  output_dir    = "${path.root}/out"
}

# Only prod has this. In a folder per environment that is one more resource block, no conditionals.
resource "local_file" "runbook" {
  filename = "${path.root}/out/prod/RUNBOOK.txt"
  content  = "prod: page payments-oncall before any apply; change window Tue-Thu 10:00-16:00 UTC."
}
