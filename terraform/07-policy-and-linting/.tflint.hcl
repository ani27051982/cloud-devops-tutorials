# Lesson 07: TFLint configuration. The terraform ruleset is bundled with tflint; the aws ruleset is a
# plugin pinned by version and downloaded by `tflint --init` (GitHub releases).
# Author: Animesh Kumar Dubey

config {
  call_module_type = "none"
}

plugin "terraform" {
  enabled = true
  preset  = "recommended"
}

plugin "aws" {
  enabled = true
  version = "0.39.0"
  source  = "github.com/terraform-linters/tflint-ruleset-aws"
}

rule "terraform_naming_convention" {
  enabled = true
  format  = "snake_case"
}

rule "terraform_documented_variables" {
  enabled = true
}

rule "terraform_documented_outputs" {
  enabled = true
}
