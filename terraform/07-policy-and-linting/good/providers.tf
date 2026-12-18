# Lesson 07 (good): the AWS provider pointed at Moto ("test"/"test" are Moto's dummy credentials).
# Author: Animesh Kumar Dubey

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
