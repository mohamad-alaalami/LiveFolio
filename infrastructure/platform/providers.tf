provider "aws" {
  region = var.aws_region

  # Refuse to run against any account other than the team's shared account.
  allowed_account_ids = [var.aws_account_id]

  default_tags {
    tags = local.default_tags
  }
}
