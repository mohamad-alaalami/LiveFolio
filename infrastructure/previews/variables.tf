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

variable "vpc_id" {
  description = "Shared-network VPC ID."
  type        = string
}

variable "public_subnet_ids" {
  description = "Public subnet IDs supplied by Dokmak's platform stack for the preview ALB and public-IP Fargate tasks."
  type        = list(string)

  validation {
    condition     = length(var.public_subnet_ids) >= 2
    error_message = "At least two public subnets are required."
  }
}

variable "preview_slot_count" {
  description = "Reusable CloudFront preview slots; deployment remains blocked until browser-origin isolation is approved."
  type        = number
  default     = 10

  validation {
    condition     = var.preview_slot_count >= 5 && var.preview_slot_count <= 20
    error_message = "preview_slot_count must be between 5 and 20."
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
    condition     = contains([512, 1024, 2048], var.fargate_memory)
    error_message = "fargate_memory must be 512, 1024, or 2048 MiB for the course runtime."
  }
}

variable "tags" {
  description = "Additional reviewed tags."
  type        = map(string)
  default     = {}
}
