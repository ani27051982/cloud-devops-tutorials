# Lesson 05 (workspaces): the same module as dir-per-env, selected by `terraform workspace`.
# Author: Animesh Kumar Dubey

# The classic workspace accident: `terraform workspace select prod` and then
# `-var-file=env/dev.tfvars`. This guard fails the plan before anything is touched. A destroy does
# not evaluate preconditions, so the validation of var.environment repeats the rule.
resource "terraform_data" "workspace_guard" {
  input = terraform.workspace

  lifecycle {
    precondition {
      condition     = terraform.workspace == var.environment
      error_message = "Workspace \"${terraform.workspace}\" does not match environment \"${var.environment}\" from the tfvars file."
    }
  }
}

module "service" {
  source = "../dir-per-env/modules/service"

  environment   = var.environment
  replicas      = var.replicas
  instance_size = var.instance_size
  log_level     = var.log_level
  output_dir    = "${path.root}/out"
}

# Prod-only resources need a condition in a shared configuration; they pile up over time.
resource "local_file" "runbook" {
  count    = var.environment == "prod" ? 1 : 0
  filename = "${path.root}/out/prod/RUNBOOK.txt"
  content  = "prod: page payments-oncall before any apply; change window Tue-Thu 10:00-16:00 UTC."
}
