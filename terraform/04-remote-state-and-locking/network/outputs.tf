# Lesson 04 (network): outputs are the only part of this state other configurations can read.
# Author: Animesh Kumar Dubey

output "vpc_id" {
  description = "ID of the VPC."
  value       = aws_vpc.main.id
}

output "vpc_cidr" {
  description = "CIDR block of the VPC."
  value       = aws_vpc.main.cidr_block
}

output "subnet_ids" {
  description = "Availability zone => subnet ID."
  value       = { for az, s in aws_subnet.private : az => s.id }
}
