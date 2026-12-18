# Lesson 06: behaviour tests for artifact-bucket. mock_provider "aws" means no endpoint, no credentials,
# no network: the provider's schema is used and every computed value is generated or taken from defaults.
# Author: Animesh Kumar Dubey

mock_provider "aws" {
  mock_resource "aws_s3_bucket" {
    defaults = {
      arn = "arn:aws:s3:::orders-artifacts-dev"
    }
  }

  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }
}

variables {
  name        = "orders-artifacts"
  environment = "dev"
  tags        = { owner = "payments" }
}

run "name_gets_the_environment_suffix_and_tags_are_merged" {
  command = plan

  assert {
    condition     = aws_s3_bucket.this.bucket == "orders-artifacts-dev"
    error_message = "the bucket name must be <name>-<environment>"
  }

  assert {
    condition     = aws_s3_bucket.this.tags == tomap({ owner = "payments", environment = "dev", managed-by = "terraform" })
    error_message = "caller tags must be merged with environment and managed-by"
  }
}

run "versioning_is_on_by_default" {
  command = plan

  assert {
    condition     = aws_s3_bucket_versioning.this.versioning_configuration[0].status == "Enabled"
    error_message = "versioning must default to Enabled"
  }
}

run "public_access_is_fully_blocked" {
  command = plan

  assert {
    condition = alltrue([
      aws_s3_bucket_public_access_block.this.block_public_acls,
      aws_s3_bucket_public_access_block.this.block_public_policy,
      aws_s3_bucket_public_access_block.this.ignore_public_acls,
      aws_s3_bucket_public_access_block.this.restrict_public_buckets,
    ])
    error_message = "all four public access block settings must be true"
  }
}

run "apply_with_mocks_returns_the_mocked_values_and_encrypts" {
  command = apply

  assert {
    condition     = output.bucket_arn == "arn:aws:s3:::orders-artifacts-dev"
    error_message = "bucket_arn must come from the mocked aws_s3_bucket"
  }

  assert {
    condition     = output.account_id == "123456789012"
    error_message = "account_id must come from the mocked aws_caller_identity"
  }

  # Checked after apply: the rule set is fully known only once every value is.
  assert {
    condition     = one(one(aws_s3_bucket_server_side_encryption_configuration.this.rule).apply_server_side_encryption_by_default).sse_algorithm == "AES256"
    error_message = "objects must be encrypted with AES256"
  }
}
