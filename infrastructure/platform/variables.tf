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

variable "cognito_admin_subject" {
  description = "Cognito subject of the one account allowed to use platform admin routes, in addition to admin-group membership."
  type        = string
  default     = "f46874d8-f051-70bf-58a7-444c35916855"

  validation {
    condition     = can(regex("^[0-9a-f-]{36}$", var.cognito_admin_subject))
    error_message = "cognito_admin_subject must be a Cognito UUID."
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

# --- Backend hosting (RDS PostgreSQL, ECR, EC2). Costs are estimated in
# docs/backend-deployment.md.

variable "db_instance_class" {
  description = "RDS instance class. db.t4g.micro is the smallest class that supports PostgreSQL 17."
  type        = string
  default     = "db.t4g.micro"
}

variable "db_engine_version" {
  description = "PostgreSQL major version. CI and local tests use 17 (docs/environment-manifest.md)."
  type        = string
  default     = "17"

  validation {
    condition     = can(regex("^[0-9]+(\\.[0-9]+)?$", var.db_engine_version))
    error_message = "db_engine_version must look like 17 or 17.5."
  }
}

variable "db_allocated_storage_gb" {
  description = "Initial gp3 storage in GiB."
  type        = number
  default     = 20

  validation {
    condition     = var.db_allocated_storage_gb >= 20 && var.db_allocated_storage_gb <= 100
    error_message = "db_allocated_storage_gb must be between 20 and 100."
  }
}

variable "db_max_allocated_storage_gb" {
  description = "Upper limit for automatic storage growth, a cost ceiling."
  type        = number
  default     = 50

  validation {
    condition     = var.db_max_allocated_storage_gb >= 20 && var.db_max_allocated_storage_gb <= 200
    error_message = "db_max_allocated_storage_gb must be between 20 and 200."
  }
}

variable "db_backup_retention_days" {
  description = "Days of automated backups (point-in-time recovery). Backup storage up to the database size is not billed."
  type        = number
  default     = 7

  validation {
    condition     = var.db_backup_retention_days >= 1 && var.db_backup_retention_days <= 35
    error_message = "db_backup_retention_days must be between 1 and 35."
  }
}

variable "db_deletion_protection" {
  description = "Refuse to delete the database through the API or Terraform until this is turned off."
  type        = bool
  default     = true
}

variable "backend_instance_type" {
  description = "EC2 instance type for the backend. x86_64 so images built on a standard laptop run unchanged."
  type        = string
  default     = "t3.small"

  validation {
    condition     = can(regex("^t3\\.", var.backend_instance_type))
    error_message = "Use a t3 (x86_64) instance type; the deploy script builds linux/amd64 images."
  }
}

variable "backend_root_volume_gb" {
  description = "Size of the encrypted gp3 root volume in GiB."
  type        = number
  default     = 20
}

variable "backend_log_retention_days" {
  description = "Retention of the backend CloudWatch log group."
  type        = number
  default     = 30
}

variable "preview_api_id" {
  description = "API Gateway ID of the preview control API, owned by the preview stack. Leave empty until it is deployed and approved: the backend role then gets no execute-api permission."
  type        = string
  default     = ""

  validation {
    condition     = var.preview_api_id == "" || can(regex("^[a-z0-9]{8,12}$", var.preview_api_id))
    error_message = "preview_api_id must be empty or an API Gateway ID."
  }
}

variable "preview_api_stage" {
  description = "Stage of the preview control API."
  type        = string
  default     = "dev"
}

variable "preview_api_routes" {
  description = "METHOD/path routes the backend may invoke (execute-api resource suffixes). The default is the route list in docs/contracts/preview-backend-invocation-policy.json on the preview branch (HJ, not merged). Narrow it to the routes the deployed backend actually calls."
  type        = list(string)
  default = [
    "DELETE/v1/portfolios/*/visitor-sessions/*",
    "GET/v1/demo-videos/*",
    "POST/v1/demo-videos/plans",
    "POST/v1/demo-videos/films",
    "DELETE/v1/demo-videos/*",
    "GET/v1/deployments/*",
    "GET/v1/previews/*",
    "GET/v1/project-domains/*",
    "GET/v1/runtime-policy",
    "POST/v1/deployments",
    "POST/v1/portfolio-visits",
    "POST/v1/previews/start",
    "POST/v1/previews/stop",
    "POST/v1/project-domains/*/retire",
    "POST/v1/projects/*/redeploy",
    "POST/v1/projects/*/secrets/retention",
    "PUT/v1/projects/*/secrets",
    "PUT/v1/runtime-policy",
    "PUT/v1/visitor-sessions/heartbeat",
  ]
}

variable "preview_sync_enabled" {
  description = "Value of PREVIEW_SYNC_ENABLED for the backend. Only meaningful once the preview integration code (migration 0006_preview_sync) is merged into main."
  type        = bool
  default     = false
}

variable "preview_cluster_name" {
  description = "Preview ECS cluster name for MONITORING_PREVIEW_CLUSTER_NAME. Empty until the preview stack publishes it."
  type        = string
  default     = ""
}

variable "preview_operations_log_group" {
  description = "Preview control-plane log group read by the admin monitoring page (MONITORING_PREVIEW_OPERATIONS_LOG_GROUP), for example /livefolio/dev/control-api. Setting it opens read-only log access to that one group: the permissions boundary gets a read-only carve-out and the backend role gets FilterLogEvents on it. Empty keeps the boundary's full denial."
  type        = string
  default     = ""

  validation {
    condition     = var.preview_operations_log_group == "" || can(regex("^/livefolio/[a-z0-9-]+/control-api$", var.preview_operations_log_group))
    error_message = "preview_operations_log_group must be empty or /livefolio/<environment>/control-api."
  }
}

variable "preview_task_log_group" {
  description = "Preview container log group read by the admin project diagnostics page (MONITORING_PREVIEW_TASK_LOG_GROUP), for example /livefolio/dev/preview-tasks. Same effect as preview_operations_log_group for that one group. Empty keeps the boundary's full denial."
  type        = string
  default     = ""

  validation {
    condition     = var.preview_task_log_group == "" || can(regex("^/livefolio/[a-z0-9-]+/preview-tasks$", var.preview_task_log_group))
    error_message = "preview_task_log_group must be empty or /livefolio/<environment>/preview-tasks."
  }
}

variable "preview_build_log_group" {
  description = "CodeBuild log group of live-project builds (MONITORING_PREVIEW_BUILD_LOG_GROUP), for example /livefolio/dev/preview-builds. Lumi reads the end of a failed build there to explain it. Same read-only carve-out as preview_task_log_group. Empty keeps the boundary's full denial."
  type        = string
  default     = ""

  validation {
    condition     = var.preview_build_log_group == "" || can(regex("^/livefolio/[a-z0-9-]+/preview-builds$", var.preview_build_log_group))
    error_message = "preview_build_log_group must be empty or /livefolio/<environment>/preview-builds."
  }
}

variable "reserved_portfolio_subdomains" {
  description = "RESERVED_PORTFOLIO_SUBDOMAINS: hostnames users may not claim (proposed list; final list is set with DNS, I04)."
  type        = string
  default     = "www,api,app,admin,auth,preview"
}

# --- Site delivery and alarms ---

variable "cloudfront_price_class" {
  description = "CloudFront price class. PriceClass_100 serves North America and Europe, the cheapest."
  type        = string
  default     = "PriceClass_100"

  validation {
    condition     = contains(["PriceClass_100", "PriceClass_200", "PriceClass_All"], var.cloudfront_price_class)
    error_message = "Use PriceClass_100, PriceClass_200 or PriceClass_All."
  }
}

variable "portfolio_domain" {
  description = "Each published portfolio is its own website at <name>.<portfolio_domain>. The domain's DNS is at Cloudflare: add the portfolio_dns_records output there, DNS only (not proxied). Empty: portfolios use the distribution's own address."
  type        = string
  default     = "livefolio.site"

  validation {
    condition     = var.portfolio_domain == "" || can(regex("^([a-z0-9]([a-z0-9-]*[a-z0-9])?[.])+[a-z]{2,}$", var.portfolio_domain))
    error_message = "portfolio_domain must be a lowercase domain name such as livefolio.site, or empty."
  }
}

variable "site_domain" {
  description = "Address of the builder site (www.<site_domain> redirects to it). DNS is at Cloudflare: add the site_dns_records output there, DNS only (not proxied). Empty: the builder uses the distribution's own address."
  type        = string
  default     = "livefolio.site"

  validation {
    condition     = var.site_domain == "" || can(regex("^([a-z0-9]([a-z0-9-]*[a-z0-9])?[.])+[a-z]{2,}$", var.site_domain))
    error_message = "site_domain must be a lowercase domain name such as livefolio.site, or empty."
  }
}

variable "alarm_email" {
  description = "Email address that receives alarm notifications. Empty creates the alarm topic with no subscriber: alarms still change state in the console but nobody is told. The subscription must be confirmed from the email."
  type        = string
  default     = ""

  validation {
    condition     = var.alarm_email == "" || can(regex("^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$", var.alarm_email))
    error_message = "alarm_email must be empty or an email address."
  }
}

variable "nat_instance_type" {
  description = "NAT instance type (arm64). t4g.nano is enough for one backend; the CPU-credit alarm says when it is not."
  type        = string
  default     = "t4g.nano"

  validation {
    condition     = can(regex("^t4g[.]", var.nat_instance_type))
    error_message = "Use a t4g (arm64) instance type: the NAT image is built for arm64."
  }
}

variable "auth_domain" {
  description = "Own address for the Cognito sign-in pages, for example auth.livefolio.site. Must be a direct subdomain of portfolio_domain (covered by its wildcard certificate). Empty keeps only the amazoncognito.com address."
  type        = string
  default     = ""

  validation {
    condition     = var.auth_domain == "" || can(regex("^[a-z0-9-]+[.][a-z0-9.-]+$", var.auth_domain))
    error_message = "auth_domain must be empty or a host name such as auth.livefolio.site."
  }
}
