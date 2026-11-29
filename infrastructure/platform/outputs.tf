# Platform stack outputs.
#
# Values the platform's own services and operators need. The preview system is a
# separate stack with its own VPC and consumes none of these: see
# docs/shared-outputs.md for the one-way integration (the backend calls the
# preview API over HTTPS).

output "account_id" {
  description = "Shared AWS account the platform stack is deployed to."
  value       = var.aws_account_id
}

output "region" {
  description = "Agreed LiveFolio region."
  value       = var.aws_region
}

output "environment" {
  description = "Environment name."
  value       = var.environment
}

output "name_prefix" {
  description = "Prefix for platform-owned resource names."
  value       = local.name_prefix
}

output "ssm_prefix" {
  description = "SSM Parameter Store path under which shared platform values will be published."
  value       = local.ssm_prefix
}

output "platform_permissions_boundary_arn" {
  description = "Permissions boundary that every platform-created IAM role must use."
  value       = aws_iam_policy.platform_boundary.arn
}

# --- Cognito (I08). Each value maps to an application setting; see
# docs/environment-manifest.md. None of these is a secret.

output "cognito_user_pool_id" {
  description = "Cognito user pool ID."
  value       = aws_cognito_user_pool.main.id
}

output "cognito_issuer" {
  description = "Value for COGNITO_ISSUER (backend)."
  value       = "https://${aws_cognito_user_pool.main.endpoint}"
}

output "cognito_app_client_id" {
  description = "Value for COGNITO_CLIENT_ID (backend) and VITE_COGNITO_CLIENT_ID (frontend build)."
  value       = aws_cognito_user_pool_client.web.id
}

output "cognito_admin_group" {
  description = "Value for COGNITO_ADMIN_GROUP (backend)."
  value       = aws_cognito_user_group.admin.name
}

output "cognito_managed_login_domain" {
  description = "Value for VITE_COGNITO_DOMAIN (frontend build): HTTPS origin of the managed login domain."
  value = (var.auth_domain == ""
    ? "https://${aws_cognito_user_pool_domain.main.domain}.auth.${var.aws_region}.amazoncognito.com"
  : "https://${var.auth_domain}")
}

output "cognito_custom_domain_dns_target" {
  description = "Add a DNS-only CNAME at Cloudflare from auth_domain to this CloudFront name (empty without auth_domain)."
  value       = var.auth_domain == "" ? "" : aws_cognito_user_pool_domain.custom[0].cloudfront_distribution
}

output "cognito_callback_urls" {
  description = "Landing URLs currently allowed for sign-in and sign-out."
  value       = local.cognito_callback_urls
}

# --- Platform network (I02). These feed this stack's own EC2 and RDS resources and
# are shown for operations. The preview system has its own independent VPC and does
# not consume these values.

output "vpc_id" {
  description = "Platform VPC (10.40.0.0/16)."
  value       = aws_vpc.main.id
}

output "public_subnet_ids" {
  description = "Two public subnets in distinct Availability Zones, with Internet Gateway routes and automatic public IPs. For the backend host."
  value       = aws_subnet.public[*].id
}

output "private_subnet_ids" {
  description = "Two isolated private subnets in distinct Availability Zones, with no Internet route. For RDS."
  value       = aws_subnet.private[*].id
}

output "vpc_cidr_block" {
  description = "CIDR block of the platform VPC."
  value       = aws_vpc.main.cidr_block
}

output "availability_zones" {
  description = "Availability Zones used by the subnets, in subnet order."
  value       = var.availability_zones
}

output "backend_security_group_id" {
  description = "Security group for the FastAPI backend host."
  value       = aws_security_group.backend.id
}

output "database_security_group_id" {
  description = "Security group for the RDS PostgreSQL instance (accepts the backend group only)."
  value       = aws_security_group.database.id
}

# --- Backend hosting (RDS, ECR, EC2). None of these is a secret. ---

output "backend_ecr_repository_url" {
  description = "ECR repository the deploy script pushes the backend image to."
  value       = aws_ecr_repository.backend.repository_url
}

output "backend_instance_id" {
  description = "EC2 instance ID of the backend host (Session Manager target, MONITORING_EC2_INSTANCE_ID)."
  value       = aws_instance.backend.id
}

output "backend_private_dns" {
  description = "Private DNS name of the backend host. It has no public address; CloudFront reaches it through a VPC origin."
  value       = aws_instance.backend.private_dns
}

output "backend_role_arn" {
  description = "ARN of the backend instance role."
  value       = aws_iam_role.backend.arn
}

output "backend_log_group_name" {
  description = "CloudWatch log group of the backend (MONITORING_PLATFORM_LOG_GROUP)."
  value       = aws_cloudwatch_log_group.backend.name
}

output "backend_config_ssm_path" {
  description = "Parameter Store path holding the backend's non-secret configuration and image tag."
  value       = local.backend_config_path
}

output "database_endpoint" {
  description = "Hostname of the RDS instance (private; resolves only inside the VPC)."
  value       = aws_db_instance.main.address
}

output "database_secret_arn" {
  description = "Secrets Manager secret holding the generated database master credentials."
  value       = aws_db_instance.main.master_user_secret[0].secret_arn
}

# --- Site delivery (S3 + CloudFront) ---

output "site_url" {
  description = "HTTPS address of the builder site (VITE_SITE_URL): site_domain when set, else the distribution's own address."
  value       = var.site_domain == "" ? "https://${aws_cloudfront_distribution.site.domain_name}/" : "https://${var.site_domain}/"
}

output "site_dns_records" {
  description = "Records to add at the site domain's DNS provider, DNS only (not proxied): certificate validation, then the domain and www to the site distribution."
  value = var.site_domain == "" ? [] : concat(
    [for option in aws_acm_certificate.site[0].domain_validation_options : {
      type  = option.resource_record_type
      name  = option.resource_record_name
      value = option.resource_record_value
    }],
    [for name in [var.site_domain, "www.${var.site_domain}"] : { type = "CNAME", name = name, value = aws_cloudfront_distribution.site.domain_name }],
  )
}

output "site_distribution_id" {
  description = "CloudFront distribution ID (cache invalidation in deploy-frontend.ps1)."
  value       = aws_cloudfront_distribution.site.id
}

output "site_distribution_arn" {
  description = "ARN to give the preview stack's protected-platform-distribution list."
  value       = aws_cloudfront_distribution.site.arn
}

output "portfolio_site_url" {
  description = "HTTPS address of the published portfolios (VITE_PORTFOLIO_SITE). Register its ARN with the preview stack's protected inventory too."
  value       = "https://${aws_cloudfront_distribution.portfolios.domain_name}"
}

output "portfolio_distribution_id" {
  description = "CloudFront distribution ID of the published portfolios (PUBLISHED_DISTRIBUTION_ID, deploy-frontend.ps1)."
  value       = aws_cloudfront_distribution.portfolios.id
}

output "portfolio_distribution_arn" {
  description = "ARN to give the preview stack's protected-platform-distribution list."
  value       = aws_cloudfront_distribution.portfolios.arn
}

output "portfolio_domain" {
  description = "Portfolios are at <name>.<this domain> (VITE_PORTFOLIO_DOMAIN). Empty when none is set."
  value       = var.portfolio_domain
}

output "portfolio_dns_records" {
  description = "Records to add at the portfolio domain's DNS provider, DNS only (not proxied): certificate validation, then every subdomain to the portfolio distribution."
  value = var.portfolio_domain == "" ? [] : concat(
    [for option in aws_acm_certificate.portfolios[0].domain_validation_options : {
      type  = option.resource_record_type
      name  = option.resource_record_name
      value = option.resource_record_value
    }],
    [{ type = "CNAME", name = "*.${var.portfolio_domain}", value = aws_cloudfront_distribution.portfolios.domain_name }],
  )
}

output "frontend_bucket_name" {
  description = "Private bucket holding the built frontend."
  value       = aws_s3_bucket.frontend.bucket
}

output "media_bucket_name" {
  description = "Private bucket for images and videos (PORTFOLIO_MEDIA_BUCKET and PROJECT_VIDEO_BUCKET)."
  value       = aws_s3_bucket.media.bucket
}

output "alarm_topic_arn" {
  description = "SNS topic that receives every platform alarm."
  value       = aws_sns_topic.alarms.arn
}

output "published_bucket_name" {
  description = "Private bucket holding every published portfolio (PUBLISHED_BUCKET)."
  value       = aws_s3_bucket.published.bucket
}

output "nat_instance_id" {
  description = "NAT instance for the private application subnets (Session Manager target)."
  value       = aws_instance.nat.id
}

output "nat_public_ip" {
  description = "Public address all outbound traffic from the backend appears to come from."
  value       = aws_eip.nat.public_ip
}

output "app_subnet_ids" {
  description = "Private application subnets (the backend). Outbound traffic goes through the NAT instance."
  value       = aws_subnet.app[*].id
}
