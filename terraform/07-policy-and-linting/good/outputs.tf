# Lesson 07 (good): outputs.
# Author: Animesh Kumar Dubey

output "bucket" {
  description = "Name of the reports bucket."
  value       = aws_s3_bucket.reports.bucket
}
