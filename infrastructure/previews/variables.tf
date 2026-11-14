variable "aws_region" {
  description = "Reviewed AWS region for preview resources."
  type        = string
}

variable "project_name" {
  description = "Resource name prefix."
  type        = string
  default     = "livefolio"
}

variable "environment" {
  description = "Deployment environment name."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be dev, staging, or prod."
  }
}

variable "queue_visibility_timeout_seconds" {
  description = "Visibility timeout for deployment jobs."
  type        = number
  default     = 180
}

variable "queue_max_receive_count" {
  description = "Failed receives before a job moves to the DLQ."
  type        = number
  default     = 5
}

variable "build_concurrency" {
  description = "Maximum concurrent CodeBuild executions."
  type        = number
  default     = 2
}

variable "log_retention_days" {
  description = "CloudWatch log retention; requires team cost review."
  type        = number
  default     = 7
}

variable "retained_images" {
  description = "Number of tagged preview images retained in ECR."
  type        = number
  default     = 5
}

variable "tags" {
  description = "Additional reviewed tags."
  type        = map(string)
  default     = {}
}
