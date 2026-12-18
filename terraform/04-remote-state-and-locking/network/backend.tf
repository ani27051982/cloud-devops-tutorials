# Lesson 04 (network): state in S3 (Moto), locked by a lock file next to it (use_lockfile, no DynamoDB).
# Author: Animesh Kumar Dubey
#
# Partial configuration: the endpoint and Moto's dummy credentials come from
# `terraform init -backend-config=../moto.s3.tfbackend`, so the same block works against
# real S3 by passing a different file (and no keys at all: use the default credential chain).

terraform {
  backend "s3" {
    bucket       = "cdt-tfstate"
    key          = "network/terraform.tfstate"
    region       = "us-east-1"
    use_lockfile = true
    encrypt      = true

    use_path_style              = true
    skip_credentials_validation = true
    skip_requesting_account_id  = true
    skip_metadata_api_check     = true
    skip_region_validation      = true
  }
}
