# Lesson 04 (bootstrap): outputs.
# Author: Animesh Kumar Dubey

output "state_bucket" {
  description = "Bucket name to use in every backend \"s3\" block."
  value       = aws_s3_bucket.state.bucket
}
