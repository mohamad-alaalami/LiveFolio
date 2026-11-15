variable "aws_account_id" {
  description = "ID of the team's shared AWS account. Supplied via an uncommitted tfvars file."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.aws_account_id))
    error_message = "aws_account_id must be a 12-digit AWS account ID."
  }
}

variable "aws_region" {
  description = "Agreed LiveFolio region. Fixed to us-east-1 by team decision."
  type        = string
  default     = "us-east-1"

  validation {
    condition     = var.aws_region == "us-east-1"
    error_message = "LiveFolio is fixed to us-east-1. Changing the region requires a team decision."
  }
}

variable "environment" {
  description = "Environment name used in resource names, tags and the state key. Same set as the preview stack. No default: choose it explicitly per deployment."
  type        = string

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be dev, staging, or prod."
  }
}

variable "owner" {
  description = "Value of the Owner tag for platform-owned resources."
  type        = string
  default     = "HasanDokmak"
}

variable "vpc_cidr" {
  description = "CIDR block of the platform VPC. The agreed value is 10.40.0.0/16. The preview VPC uses 10.50.0.0/16, so the two never overlap."
  type        = string
  default     = "10.40.0.0/16"

  validation {
    condition     = can(cidrhost(var.vpc_cidr, 0)) && endswith(var.vpc_cidr, "/16")
    error_message = "vpc_cidr must be a valid /16 CIDR block."
  }
}

variable "availability_zones" {
  description = "Exactly two Availability Zones. Each gets one public and one private subnet (RDS needs two zones)."
  type        = list(string)
  default     = ["us-east-1a", "us-east-1b"]

  validation {
    condition     = length(var.availability_zones) == 2 && length(distinct(var.availability_zones)) == 2
    error_message = "Provide exactly two distinct Availability Zones."
  }

  validation {
    condition     = alltrue([for az in var.availability_zones : startswith(az, var.aws_region)])
    error_message = "Availability Zones must be in the project region."
  }
}

variable "backend_port" {
  description = "TCP port the backend container listens on. Must equal EXPOSE in apps/api/Dockerfile (checked by tests/check_network_plan.py)."
  type        = number
  default     = 8000

  validation {
    condition     = var.backend_port >= 1024 && var.backend_port <= 65535
    error_message = "backend_port must be between 1024 and 65535."
  }
}

variable "cognito_admin_group_name" {
  description = "Cognito group that grants admin rights. Must equal COGNITO_ADMIN_GROUP in .env.example (checked by tests/check_cognito_plan.py)."
  type        = string
  default     = "admins"

  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]{1,128}$", var.cognito_admin_group_name))
    error_message = "cognito_admin_group_name must be 1-128 letters, digits, underscores, dots or hyphens."
  }
}

variable "cognito_domain_prefix" {
  description = "Prefix of the Cognito managed login domain (<prefix>.auth.us-east-1.amazoncognito.com). Null uses livefolio-<environment>-auth."
  type        = string
  default     = null

  validation {
    condition     = var.cognito_domain_prefix == null || can(regex("^[a-z0-9]([a-z0-9-]{0,48}[a-z0-9])?$", var.cognito_domain_prefix))
    error_message = "cognito_domain_prefix must be lowercase letters, digits and hyphens."
  }

  validation {
    condition     = var.cognito_domain_prefix == null || !can(regex("(aws|amazon|cognito)", var.cognito_domain_prefix))
    error_message = "Cognito rejects domain prefixes that contain aws, amazon or cognito."
  }
}

variable "additional_callback_urls" {
  description = "Extra exact landing URLs allowed for sign-in and sign-out, for example the CloudFront or production site root. HTTPS (or plain HTTP on localhost or 127.0.0.1), trailing slash, no wildcards."
  type        = list(string)
  default     = []

  validation {
    condition = alltrue([
      for url in var.additional_callback_urls :
      can(regex("^(https://|http://localhost[:/]|http://127\\.0\\.0\\.1[:/])[^*?#]+/$", url))
    ])
    error_message = "Each URL must start with https:// (or http://localhost or http://127.0.0.1), end with /, and contain no wildcard, query or fragment."
  }
}
