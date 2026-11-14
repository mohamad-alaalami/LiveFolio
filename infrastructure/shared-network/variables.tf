variable "aws_region" {
  description = "AWS region for the shared network."
  type        = string
  default     = "us-east-1"

  validation {
    condition     = var.aws_region == "us-east-1"
    error_message = "The team selected us-east-1 for the course environment."
  }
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

variable "vpc_cidr" {
  description = "CIDR for the shared VPC."
  type        = string
  default     = "10.40.0.0/16"
}

variable "availability_zones" {
  description = "Exactly two availability zones for resilient ALB/RDS placement."
  type        = list(string)
  default     = ["us-east-1a", "us-east-1b"]

  validation {
    condition     = length(var.availability_zones) == 2 && length(distinct(var.availability_zones)) == 2
    error_message = "Provide exactly two distinct availability zones."
  }
}

variable "public_subnet_cidrs" {
  description = "Public subnet CIDRs used by the ALB and public-IP Fargate tasks."
  type        = list(string)
  default     = ["10.40.0.0/24", "10.40.1.0/24"]

  validation {
    condition     = length(var.public_subnet_cidrs) == 2
    error_message = "Provide exactly two public subnet CIDRs."
  }
}

variable "private_subnet_cidrs" {
  description = "Isolated private subnet CIDRs reserved for RDS. No NAT route is created."
  type        = list(string)
  default     = ["10.40.10.0/24", "10.40.11.0/24"]

  validation {
    condition     = length(var.private_subnet_cidrs) == 2
    error_message = "Provide exactly two private subnet CIDRs."
  }
}

variable "preview_slot_count" {
  description = "Number of pre-created CloudFront HTTPS preview slots."
  type        = number
  default     = 10

  validation {
    condition     = var.preview_slot_count >= 5 && var.preview_slot_count <= 20
    error_message = "preview_slot_count must be between 5 and 20."
  }
}

variable "tags" {
  description = "Additional reviewed tags."
  type        = map(string)
  default     = {}
}
