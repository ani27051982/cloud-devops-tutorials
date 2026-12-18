# Lesson 06: override_data and override_resource replace one object's values for one run, on top of a mock.
# Author: Animesh Kumar Dubey

mock_provider "aws" {}

variables {
  name        = "orders-artifacts"
  environment = "staging"
  tags        = { owner = "payments" }
}

run "another_account_and_a_fixed_arn" {
  command = apply

  override_data {
    target = data.aws_caller_identity.current
    values = {
      account_id = "210987654321"
    }
  }

  override_resource {
    target = aws_s3_bucket.this
    values = {
      arn = "arn:aws:s3:::orders-artifacts-staging"
    }
  }

  assert {
    condition     = output.account_id == "210987654321"
    error_message = "override_data must replace the mocked account id"
  }

  assert {
    condition     = output.bucket_arn == "arn:aws:s3:::orders-artifacts-staging"
    error_message = "override_resource must replace the generated arn"
  }

  assert {
    condition     = output.bucket_name == "orders-artifacts-staging"
    error_message = "values the configuration sets are not overridden"
  }
}
