# Lesson 04 (app): outputs.
# Author: Animesh Kumar Dubey

output "security_group_id" {
  description = "ID of the app security group."
  value       = aws_security_group.app.id
}

output "vpc_id" {
  description = "VPC the security group was created in, as read from the network state."
  value       = aws_security_group.app.vpc_id
}

output "subnet_count" {
  description = "Number of subnets the network state exposes."
  value       = length(local.network.subnet_ids)
}
