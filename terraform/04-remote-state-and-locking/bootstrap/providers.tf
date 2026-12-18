# Lesson 04 (bootstrap): the AWS provider pointed at Moto, the local AWS emulator. No AWS account is used.
# Author: Animesh Kumar Dubey
#
# "test"/"test" are Moto's dummy credentials. The skip_* flags stop the provider from calling
# STS and the EC2 metadata service, which a real account needs and an emulator does not.

provider "aws" {
  region                      = var.region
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

  default_tags {
    tags = {
      lesson     = "04-remote-state-and-locking"
      managed-by = "terraform"
    }
  }
}
