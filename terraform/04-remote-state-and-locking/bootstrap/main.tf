# Lesson 04 (bootstrap): the state bucket. Its own state stays local: the bucket cannot store
# the state of the apply that creates it (the classic chicken-and-egg of remote state).
# Author: Animesh Kumar Dubey

resource "aws_s3_bucket" "state" {
  bucket = var.state_bucket

  # Lesson only: lets `terraform destroy` empty the bucket. Never on a real state bucket.
  force_destroy = true
}

# Every write of a state file becomes a new object version: a bad apply can be rolled back.
resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}
