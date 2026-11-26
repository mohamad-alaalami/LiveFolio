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

variable "project_domain_warn_at" {
  description = "CloudFront distribution count that triggers the capacity alarm."
  type        = number
  default     = 400

  validation {
    condition     = var.project_domain_warn_at >= 1 && var.project_domain_warn_at < var.project_domain_stop_at
    error_message = "project_domain_warn_at must be positive and below project_domain_stop_at."
  }
}

variable "project_domain_stop_at" {
  description = "Application ceiling that blocks new project domains while preserving quota headroom."
  type        = number
  default     = 450

  validation {
    condition     = var.project_domain_stop_at <= 500
    error_message = "project_domain_stop_at cannot exceed the reviewed 500-distribution account quota."
  }
}

variable "fargate_cpu" {
  description = "Default Fargate CPU units for one preview."
  type        = number
  default     = 256

  validation {
    condition     = contains([256, 512, 1024], var.fargate_cpu)
    error_message = "fargate_cpu must be 256, 512, or 1024 for the course runtime."
  }
}

variable "fargate_memory" {
  description = "Default Fargate memory MiB for one preview."
  type        = number
  default     = 512

  validation {
    condition     = contains([512, 1024, 2048], var.fargate_memory) && (var.fargate_cpu != 512 || var.fargate_memory >= 1024) && (var.fargate_cpu != 1024 || var.fargate_memory >= 2048)
    error_message = "Memory must be 512/1024/2048 MiB, at least 1024 for CPU=512 and 2048 for CPU=1024."
  }
}

variable "protected_platform_distribution_arns" {
  description = "Complete reviewed ARN inventory of platform/unowned CloudFront distributions. Explicitly pass [] only when inventory confirms none exist."
  type        = set(string)

  validation {
    condition     = alltrue([for arn in var.protected_platform_distribution_arns : can(regex("^arn:aws:cloudfront::[0-9]{12}:distribution/[A-Z0-9]+$", arn))])
    error_message = "Protection entries must be exact CloudFront distribution ARNs; wildcards are not accepted."
  }
}

variable "platform_distribution_inventory_confirmed" {
  description = "Attest that the read-only distribution inventory check passed against the supplied protection list before this plan."
  type        = bool
  default     = false
}

variable "tags" {
  description = "Additional reviewed tags."
  type        = map(string)
  default     = {}
}
