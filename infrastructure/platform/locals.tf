# Naming and tagging for the PLATFORM workstream.
#
# Conventions follow what is already implemented in the preview stack
# (infrastructure/previews/ on the HJ branch): names are
# livefolio-<environment>-<workstream>-<component>, and tag values are
# capitalised (Workstream = "Previews", ManagedBy = "Terraform").
#
# The preview workstream's identifiers are referenced here only so the platform
# stack can DENY itself access to them. This stack never creates preview
# resources.

locals {
  project = "livefolio"

  # Lowercase form for names and paths; capitalised form for the tag value.
  workstream     = "platform"
  workstream_tag = "Platform"

  name_prefix = "${local.project}-${var.environment}-${local.workstream}"

  # SSM parameter path under which shared platform outputs will be published.
  ssm_prefix = "/${local.project}/${var.environment}/${local.workstream}"

  # Subnet layout inside the /16: public 10.40.0.0/24 and 10.40.1.0/24, isolated
  # private 10.40.10.0/24 and 10.40.11.0/24. Derived from the VPC CIDR so the
  # subnets always fit inside it.
  public_subnet_cidrs  = [for n in [0, 1] : cidrsubnet(var.vpc_cidr, 8, n)]
  private_subnet_cidrs = [for n in [10, 11] : cidrsubnet(var.vpc_cidr, 8, n)]
  # Private application subnets (the backend): outbound through the NAT instance (nat.tf).
  app_subnet_cidrs = [for n in [20, 21] : cidrsubnet(var.vpc_cidr, 8, n)]

  # Cognito managed login domain prefix (globally unique per region).
  cognito_domain_prefix = coalesce(var.cognito_domain_prefix, "${local.project}-${var.environment}-auth")

  # Landing URLs the frontend may return to after sign-in or sign-out.
  # apps/web/vite.config.js serves the dev server (port 5173) and the preview
  # server (port 4173) on host 127.0.0.1 and the README tells developers to open
  # them there; auth.js sends the page's own origin as redirect_uri. "localhost"
  # reaches the same servers, so both spellings are registered. Cognito accepts
  # plain HTTP only for loopback hosts (localhost, 127.0.0.1, [::1]). Hosted
  # environments are added through var.additional_callback_urls once their
  # address exists.
  cognito_callback_urls = distinct(concat(
    [
      "http://127.0.0.1:5173/",
      "http://localhost:5173/",
      "http://127.0.0.1:4173/",
      "http://localhost:4173/",
    ],
    ["https://${aws_cloudfront_distribution.site.domain_name}/"],
    var.site_domain == "" ? [] : ["https://${var.site_domain}/"],
    var.additional_callback_urls,
  ))

  default_tags = {
    Project     = local.project
    Environment = var.environment
    Workstream  = local.workstream_tag
    Stack       = "platform"
    Owner       = var.owner
    ManagedBy   = "Terraform"
  }

  # Identifiers belonging to Hasan Hijazi's preview workstream. The tag is
  # compared case-insensitively in IAM and in the plan check.
  preview_workstream_tag = "Previews"
  preview_name_pattern   = "${local.project}-*-previews-*"
  preview_ssm_pattern    = "/${local.project}/*/previews/*"
  # His CodeBuild log group is /livefolio/<env>/preview-builds.
  preview_log_group_pattern = "/${local.project}/*/preview*"

  # Preview log groups the admin monitoring pages may READ (and nothing else). Empty by default.
  # Both the boundary carve-out and the backend role's identity policy are built from this list.
  preview_readable_log_groups = compact([var.preview_operations_log_group, var.preview_task_log_group, var.preview_build_log_group])
  preview_readable_log_arns = flatten([
    for group in local.preview_readable_log_groups : [
      "arn:aws:logs:*:*:log-group:${group}",
      "arn:aws:logs:*:*:log-group:${group}:*",
    ]
  ])
  preview_log_read_actions = ["logs:DescribeLogStreams", "logs:FilterLogEvents", "logs:GetLogEvents"]
}
