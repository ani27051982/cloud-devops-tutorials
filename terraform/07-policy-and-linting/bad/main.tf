# Lesson 07 (bad): deliberately broken. Every problem below is caught by at least one tool;
# tests/ prove which tool catches which. Never copy anything from this file.
# Author: Animesh Kumar Dubey

terraform {
  # no required_version                                        -> tflint terraform_required_version
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "6.8.0"
    }
  }
}

provider "aws" {
  region                      = "us-east-1"
  access_key                  = "test"
  secret_key                  = "test"
  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_requesting_account_id  = true
  s3_use_path_style           = true

  endpoints {
    s3  = var.aws_endpoint
    ec2 = var.aws_endpoint
    sts = var.aws_endpoint
  }
}

variable "aws_endpoint" {
  default = "http://localhost:5000" # no description, no type -> tflint documented/typed variables
}

variable "unused" {
  description = "Declared and never used."
  type        = string
  default     = "x" # -> tflint terraform_unused_declarations
}

resource "aws_s3_bucket" "Reports" { # not snake_case -> tflint terraform_naming_convention
  bucket = "orders-reports-bad"
  # no tags                                                    -> OPA required tags
  # no versioning, no public access block                      -> Checkov CKV_AWS_21, CKV2_AWS_6
}

resource "aws_s3_bucket_ownership_controls" "reports" {
  bucket = aws_s3_bucket.Reports.id
  rule {
    object_ownership = "BucketOwnerPreferred"
  }
}

resource "aws_s3_bucket_acl" "reports" {
  depends_on = [aws_s3_bucket_ownership_controls.reports]
  bucket     = aws_s3_bucket.Reports.id
  acl        = "public-read" # -> Checkov CKV_AWS_20, OPA public ACL
}

resource "aws_security_group" "bastion" {
  name        = "bastion"
  description = "too open"

  ingress {
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"] # -> Checkov CKV_AWS_24, OPA open SSH; no description -> CKV_AWS_23
  }
}

resource "aws_instance" "bastion" {
  ami                    = "ami-0abcdef1234567890"
  instance_type          = "t2.superlarge" # does not exist -> tflint aws_instance_invalid_type
  vpc_security_group_ids = [aws_security_group.bastion.id]
  # IMDSv1 allowed, root volume unencrypted                   -> Checkov CKV_AWS_79, CKV_AWS_8; OPA
}
