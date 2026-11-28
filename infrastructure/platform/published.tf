# Published portfolios: one private S3 bucket, one prefix per portfolio.
#
#   published/<subdomain>/site.json       the live content
#   published/<subdomain>/media/<file>    its images and videos
#
# The backend's publishing worker writes it; CloudFront serves /published/* from it, so the
# backend is not involved when a visitor opens a portfolio. Replacing site.json is the
# single step that makes a new version public (apps/api/static_publisher.py).

locals {
  published_bucket_name = "${local.name_prefix}-published-${var.aws_account_id}-${var.aws_region}"
}

resource "aws_s3_bucket" "published" {
  bucket = local.published_bucket_name

  tags = {
    Name = local.published_bucket_name
  }
}

resource "aws_s3_bucket_public_access_block" "published" {
  bucket                  = aws_s3_bucket.published.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "published" {
  bucket = aws_s3_bucket.published.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "published" {
  bucket = aws_s3_bucket.published.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# No versioning: PostgreSQL holds both published versions and the worker rebuilds the
# files from it. Versions would only keep deleted portfolios' media around.
resource "aws_s3_bucket_lifecycle_configuration" "published" {
  bucket = aws_s3_bucket.published.id

  rule {
    id     = "abort-incomplete-uploads"
    status = "Enabled"

    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

data "aws_iam_policy_document" "published_bucket" {
  statement {
    sid       = "AllowCloudFrontRead"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.published.arn}/published/*"]

    principals {
      type        = "Service"
      identifiers = ["cloudfront.amazonaws.com"]
    }

    # Only the portfolio distribution, not every CloudFront distribution.
    condition {
      test     = "StringEquals"
      variable = "AWS:SourceArn"
      values   = [aws_cloudfront_distribution.portfolios.arn]
    }
  }

  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.published.arn, "${aws_s3_bucket.published.arn}/*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "published" {
  bucket = aws_s3_bucket.published.id
  policy = data.aws_iam_policy_document.published_bucket.json

  depends_on = [aws_s3_bucket_public_access_block.published]
}
