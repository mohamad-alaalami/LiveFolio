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
  value       = "https://${aws_cognito_user_pool_domain.main.domain}.auth.${var.aws_region}.amazoncognito.com"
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
