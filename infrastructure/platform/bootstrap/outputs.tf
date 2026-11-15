output "state_bucket_name" {
  description = "Bucket to use as `bucket` in the platform stack's backend.hcl."
  value       = aws_s3_bucket.state.bucket
}

output "state_bucket_arn" {
  description = "ARN of the platform state bucket."
  value       = aws_s3_bucket.state.arn
}
