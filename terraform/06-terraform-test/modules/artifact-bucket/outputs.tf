# Lesson 06 module artifact-bucket: outputs (asserted by the tests, with mocks and against Moto).
# Author: Animesh Kumar Dubey

output "bucket_name" {
  description = "Full bucket name."
  value       = aws_s3_bucket.this.bucket
}

output "bucket_arn" {
  description = "Bucket ARN."
  value       = aws_s3_bucket.this.arn
}

output "versioning_status" {
  description = "Enabled or Suspended."
  value       = aws_s3_bucket_versioning.this.versioning_configuration[0].status
}

output "account_id" {
  description = "Account the bucket was created in."
  value       = data.aws_caller_identity.current.account_id
}
