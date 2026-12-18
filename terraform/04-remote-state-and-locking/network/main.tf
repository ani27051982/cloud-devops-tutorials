# Lesson 04 (network): a VPC and one subnet per zone. Its state lives in S3; app reads its outputs.
# Author: Animesh Kumar Dubey

resource "aws_vpc" "main" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags = {
    Name = "orders-network"
  }
}

resource "aws_subnet" "private" {
  for_each          = var.subnets
  vpc_id            = aws_vpc.main.id
  cidr_block        = each.value
  availability_zone = each.key
  tags = {
    Name = "orders-private-${each.key}"
  }
}
