# Lesson 04 (app): reads the network state from S3 and builds on it; holds its own lock while applying.
# Author: Animesh Kumar Dubey

# Read-only access to another configuration's outputs. Needs read access to the whole state
# object (every attribute, secrets included), which is why many teams publish outputs elsewhere.
data "terraform_remote_state" "network" {
  backend = "s3"
  config = {
    bucket                      = var.state_bucket
    key                         = "network/terraform.tfstate"
    region                      = var.region
    endpoints                   = { s3 = var.aws_endpoint }
    access_key                  = "test"
    secret_key                  = "test"
    use_path_style              = true
    skip_credentials_validation = true
    skip_requesting_account_id  = true
    skip_metadata_api_check     = true
    skip_region_validation      = true
  }
}

locals {
  network = data.terraform_remote_state.network.outputs
}

resource "aws_security_group" "app" {
  name        = "orders-app"
  description = "orders service: 8080 from inside the VPC only"
  vpc_id      = local.network.vpc_id

  ingress {
    description = "orders HTTP from the VPC"
    from_port   = 8080
    to_port     = 8080
    protocol    = "tcp"
    cidr_blocks = [local.network.vpc_cidr]
  }

  egress {
    description = "all outbound"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

# Stands in for a slow resource (a database takes 5-15 minutes). The marker file tells the
# lock demo that this apply holds the lock; it is removed when the step ends. Provisioners run
# only on create, so a new delay replaces the resource (triggers_replace) to run it again.
resource "terraform_data" "slow_step" {
  triggers_replace = var.apply_delay_seconds

  provisioner "local-exec" {
    command = "echo started > .apply-in-progress && sleep ${var.apply_delay_seconds} && rm -f .apply-in-progress"
  }
}
