# Lesson 06: every input rule and the prod precondition, proved with expect_failures (plan only, mocked).
# Author: Animesh Kumar Dubey

mock_provider "aws" {}

variables {
  name        = "orders-artifacts"
  environment = "dev"
  tags        = { owner = "payments" }
}

run "rejects_an_invalid_bucket_name" {
  command = plan

  variables {
    name = "Orders_Artifacts"
  }

  expect_failures = [var.name]
}

run "rejects_an_unknown_environment" {
  command = plan

  variables {
    environment = "qa"
  }

  expect_failures = [var.environment]
}

run "rejects_tags_without_an_owner" {
  command = plan

  variables {
    tags = { team = "payments" }
  }

  expect_failures = [var.tags]
}

run "prod_refuses_to_suspend_versioning" {
  command = plan

  variables {
    environment        = "prod"
    versioning_enabled = false
  }

  expect_failures = [aws_s3_bucket.this]
}

run "dev_may_suspend_versioning" {
  command = plan

  variables {
    versioning_enabled = false
  }

  assert {
    condition     = aws_s3_bucket_versioning.this.versioning_configuration[0].status == "Suspended"
    error_message = "dev may suspend versioning"
  }
}
