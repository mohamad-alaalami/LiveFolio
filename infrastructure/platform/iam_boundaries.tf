# Permissions boundary for every IAM role the platform stack creates
# (e.g. the future backend EC2 instance role).
#
# A boundary only caps permissions; each role still needs its own narrow
# identity policy. This boundary guarantees that no platform-created role can:
#   * touch resources tagged Workstream = previews, or create resources with that tag
#   * touch resources that follow the preview naming pattern
#   * touch preview Terraform state (any S3 key under previews/)
#   * remove or alter its own boundary, or create roles without it
#
# Tag conditions are not supported by every AWS action, so the name-based
# denies and the CI plan check (tests/check_plan_ownership.py) back them up.
#
# Not in this file (pending team decisions): the Terraform plan/apply roles,
# the GitHub OIDC provider, and any access granted to preview identities.
#
# Known future exception: the FastAPI backend role must call Hasan Hijazi's
# private preview API. Once the IAM auth mechanism is agreed (CONTRACTS.md §5,
# currently UNDEFINED), that single invoke permission needs a reviewed carve-out
# here. Until then this boundary blocks it, by design.

data "aws_iam_policy_document" "platform_boundary" {
  statement {
    sid       = "AllowWithinBoundary"
    effect    = "Allow"
    actions   = ["*"]
    resources = ["*"]
  }

  # Everything tagged Workstream=Previews is denied, except that the log groups the admin
  # monitoring pages read (local.preview_readable_log_groups, empty by default) may be READ.
  # The carve-out cannot write, delete or change them, and the backend's identity policy
  # still has to grant each read separately.
  dynamic "statement" {
    for_each = length(local.preview_readable_log_arns) == 0 ? [1] : []

    content {
      sid       = "DenyPreviewTaggedResources"
      effect    = "Deny"
      actions   = ["*"]
      resources = ["*"]

      condition {
        test     = "StringEqualsIgnoreCase"
        variable = "aws:ResourceTag/Workstream"
        values   = [local.preview_workstream_tag]
      }
    }
  }

  dynamic "statement" {
    for_each = length(local.preview_readable_log_arns) == 0 ? [] : [1]

    content {
      sid           = "DenyPreviewTaggedResourcesExceptReadableLogs"
      effect        = "Deny"
      actions       = ["*"]
      not_resources = local.preview_readable_log_arns

      condition {
        test     = "StringEqualsIgnoreCase"
        variable = "aws:ResourceTag/Workstream"
        values   = [local.preview_workstream_tag]
      }
    }
  }

  dynamic "statement" {
    for_each = length(local.preview_readable_log_arns) == 0 ? [] : [1]

    content {
      sid         = "DenyPreviewTaggedLogsExceptReads"
      effect      = "Deny"
      not_actions = local.preview_log_read_actions
      resources   = local.preview_readable_log_arns

      condition {
        test     = "StringEqualsIgnoreCase"
        variable = "aws:ResourceTag/Workstream"
        values   = [local.preview_workstream_tag]
      }
    }
  }

  statement {
    sid       = "DenyCreatingPreviewTaggedResources"
    effect    = "Deny"
    actions   = ["*"]
    resources = ["*"]

    condition {
      test     = "StringEqualsIgnoreCase"
      variable = "aws:RequestTag/Workstream"
      values   = [local.preview_workstream_tag]
    }
  }

  statement {
    sid     = "DenyPreviewNamedResources"
    effect  = "Deny"
    actions = ["*"]
    # A trailing * also matches "/..." and ":..." suffixes, so object, log-stream
    # and task ARNs under these patterns are covered without separate entries.
    resources = [
      "arn:aws:s3:::${local.preview_name_pattern}",
      "arn:aws:s3:::*/previews/*",
      "arn:aws:sqs:*:*:${local.preview_name_pattern}",
      "arn:aws:ecr:*:*:repository/${local.preview_name_pattern}",
      "arn:aws:ecs:*:*:*/${local.preview_name_pattern}",
      "arn:aws:codebuild:*:*:project/${local.preview_name_pattern}",
      "arn:aws:dynamodb:*:*:table/${local.preview_name_pattern}",
      "arn:aws:logs:*:*:log-group:${local.preview_name_pattern}",
      "arn:aws:iam::*:role/${local.preview_name_pattern}",
      "arn:aws:iam::*:policy/${local.preview_name_pattern}",
      "arn:aws:ssm:*:*:parameter${local.preview_ssm_pattern}",
    ]
  }

  # Preview log groups by name pattern. Fully denied, except that the configured readable groups
  # allow read actions only (the same list as above; reads of other groups stay denied by the
  # tag statement and by the identity policy, which names the groups exactly).
  dynamic "statement" {
    for_each = length(local.preview_readable_log_arns) == 0 ? [1] : []

    content {
      sid       = "DenyPreviewLogGroups"
      effect    = "Deny"
      actions   = ["*"]
      resources = ["arn:aws:logs:*:*:log-group:${local.preview_log_group_pattern}"]
    }
  }

  dynamic "statement" {
    for_each = length(local.preview_readable_log_arns) == 0 ? [] : [1]

    content {
      sid         = "DenyPreviewLogGroupsExceptReads"
      effect      = "Deny"
      not_actions = local.preview_log_read_actions
      resources   = ["arn:aws:logs:*:*:log-group:${local.preview_log_group_pattern}"]
    }
  }

  statement {
    sid    = "DenyBoundaryTampering"
    effect = "Deny"
    actions = [
      "iam:DeleteRolePermissionsBoundary",
      "iam:DeleteUserPermissionsBoundary",
    ]
    resources = ["*"]
  }

  statement {
    sid    = "DenyEditingThisBoundary"
    effect = "Deny"
    actions = [
      "iam:CreatePolicyVersion",
      "iam:DeletePolicy",
      "iam:DeletePolicyVersion",
      "iam:SetDefaultPolicyVersion",
    ]
    resources = ["arn:aws:iam::${var.aws_account_id}:policy/livefolio/platform/${local.name_prefix}-permissions-boundary"]
  }

  statement {
    sid    = "DenyRolesWithoutThisBoundary"
    effect = "Deny"
    actions = [
      "iam:CreateRole",
      "iam:PutRolePermissionsBoundary",
      "iam:CreateUser",
      "iam:PutUserPermissionsBoundary",
    ]
    resources = ["*"]

    condition {
      test     = "StringNotEquals"
      variable = "iam:PermissionsBoundary"
      values   = ["arn:aws:iam::${var.aws_account_id}:policy/livefolio/platform/${local.name_prefix}-permissions-boundary"]
    }
  }
}

resource "aws_iam_policy" "platform_boundary" {
  name        = "${local.name_prefix}-permissions-boundary"
  path        = "/livefolio/platform/"
  description = "Permissions boundary for IAM roles created by the LiveFolio platform stack. Denies access to preview-workstream resources."
  policy      = data.aws_iam_policy_document.platform_boundary.json
}
