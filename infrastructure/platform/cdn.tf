# CloudFront: the builder site (this distribution) and the published portfolios (below).
#
#   /*          the built frontend in S3 (private bucket, origin access control)
#   /api/*      the FastAPI backend on EC2, never cached, Authorization header and
#   /health     query strings forwarded, all HTTP methods
#
# Single-page-app fallback: a viewer-request function maps paths without a file
# extension (/builder, /<name>, ...) to /index.html. It is attached only to the
# frontend behavior. CloudFront "custom error responses" are deliberately NOT used:
# they apply to the whole distribution and would turn a backend 403/404/5xx into
# index.html (docs/integration/platform-preview-handoff on the HJ branch).
#
# The distribution is tagged Workstream=Platform (provider default tags). Its ARN has
# to be added to the preview stack's protected-platform inventory (docs/backend-deployment.md).

data "aws_cloudfront_cache_policy" "optimized" {
  name = "Managed-CachingOptimized"
}

data "aws_cloudfront_cache_policy" "disabled" {
  name = "Managed-CachingDisabled"
}

# Forwards every viewer header (including Authorization), cookie and query string,
# except Host, so the origin sees its own host name.
data "aws_cloudfront_origin_request_policy" "all_viewer_except_host" {
  name = "Managed-AllViewerExceptHostHeader"
}

data "aws_cloudfront_response_headers_policy" "security" {
  name = "Managed-SecurityHeadersPolicy"
}

resource "aws_cloudfront_origin_access_control" "frontend" {
  name                              = "${local.name_prefix}-frontend"
  description                       = "CloudFront access to the private frontend bucket"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_vpc_origin" "backend" {
  vpc_origin_endpoint_config {
    name                   = "${local.name_prefix}-backend"
    arn                    = aws_instance.backend.arn
    http_port              = var.backend_port
    https_port             = 443
    origin_protocol_policy = "http-only"

    origin_ssl_protocols {
      quantity = 1
      items    = ["TLSv1.2"]
    }
  }

  tags = {
    Name = "${local.name_prefix}-backend"
  }
}

resource "aws_cloudfront_function" "spa_fallback" {
  name    = "${local.name_prefix}-spa-fallback"
  runtime = "cloudfront-js-2.0"
  comment = "Serve index.html for single-page-app routes (paths without a file extension)"
  publish = true
  code    = file("${path.module}/cdn/spa-fallback.js")
}

resource "aws_cloudfront_distribution" "site" {
  enabled             = true
  is_ipv6_enabled     = true
  http_version        = "http2and3"
  comment             = "${local.name_prefix} site: frontend and /api"
  default_root_object = "index.html"
  price_class         = var.cloudfront_price_class

  origin {
    origin_id                = "frontend"
    domain_name              = aws_s3_bucket.frontend.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.frontend.id
  }

  # The backend has no public address. CloudFront reaches it through a VPC origin: a
  # CloudFront-managed network interface inside the private application subnet, over HTTP
  # on the container port (no certificate on the host, by decision). The traffic never
  # crosses the Internet. The origin name is the instance private DNS name.
  origin {
    origin_id   = "backend"
    domain_name = aws_instance.backend.private_dns

    vpc_origin_config {
      vpc_origin_id            = aws_cloudfront_vpc_origin.backend.id
      origin_read_timeout      = 60
      origin_keepalive_timeout = 5
    }
  }

  default_cache_behavior {
    target_origin_id           = "frontend"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = data.aws_cloudfront_cache_policy.optimized.id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.spa_fallback.arn
    }
  }

  ordered_cache_behavior {
    path_pattern               = "/api/*"
    target_origin_id           = "backend"
    viewer_protocol_policy     = "https-only"
    allowed_methods            = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = data.aws_cloudfront_cache_policy.disabled.id
    origin_request_policy_id   = data.aws_cloudfront_origin_request_policy.all_viewer_except_host.id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id
  }

  ordered_cache_behavior {
    path_pattern               = "/health"
    target_origin_id           = "backend"
    viewer_protocol_policy     = "https-only"
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    cache_policy_id            = data.aws_cloudfront_cache_policy.disabled.id
    origin_request_policy_id   = data.aws_cloudfront_origin_request_policy.all_viewer_except_host.id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  # The default *.cloudfront.net certificate: HTTPS with no domain. A custom domain
  # needs an ACM certificate in us-east-1 and is a later decision (I04).
  # The builder is at <site_domain>; www.<site_domain> reaches it too and the app moves
  # visitors to the bare domain (main.jsx, VITE_SITE_URL). This exact www name wins over
  # the portfolios' *.<portfolio_domain>.
  aliases = var.site_domain == "" ? [] : [var.site_domain, "www.${var.site_domain}"]

  viewer_certificate {
    cloudfront_default_certificate = var.site_domain == ""
    acm_certificate_arn            = var.site_domain == "" ? null : aws_acm_certificate_validation.site[0].certificate_arn
    ssl_support_method             = var.site_domain == "" ? null : "sni-only"
    minimum_protocol_version       = var.site_domain == "" ? null : "TLSv1.2_2021"
  }

  tags = {
    Name = "${local.name_prefix}-site"
  }
}

# DNS for the domain is at Cloudflare: the validation records are in the site_dns_records output.
resource "aws_acm_certificate" "site" {
  count                     = var.site_domain == "" ? 0 : 1
  domain_name               = var.site_domain
  subject_alternative_names = ["www.${var.site_domain}"]
  validation_method         = "DNS"

  lifecycle {
    create_before_destroy = true
  }

  tags = {
    Name = "${local.name_prefix}-site"
  }
}

resource "aws_acm_certificate_validation" "site" {
  count           = length(aws_acm_certificate.site)
  certificate_arn = aws_acm_certificate.site[0].arn
}

# Published portfolios: a second distribution with its own address, so portfolios share
# nothing with the builder (no origin, no storage, no sign-in session).
#
#   /*               the same frontend build; it shows a portfolio for /<name> (main.jsx)
#   /published/*     the static portfolios (published.tf)
#   /api/public/*    the visitor API only: live project launch, status, heartbeat, views.
#                    Owner and admin APIs are not routed here.
#
# Live projects still open inside the portfolio page, in an iframe on each project's own
# distribution (preview stack). They must stay on their own origin: the iframe allows scripts.
resource "aws_cloudfront_distribution" "portfolios" {
  enabled             = true
  is_ipv6_enabled     = true
  http_version        = "http2and3"
  comment             = "${local.name_prefix} published portfolios"
  default_root_object = "index.html"
  price_class         = var.cloudfront_price_class

  origin {
    origin_id                = "frontend"
    domain_name              = aws_s3_bucket.frontend.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.frontend.id
  }

  origin {
    origin_id                = "published"
    domain_name              = aws_s3_bucket.published.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.frontend.id
  }

  origin {
    origin_id   = "backend"
    domain_name = aws_instance.backend.private_dns

    vpc_origin_config {
      vpc_origin_id            = aws_cloudfront_vpc_origin.backend.id
      origin_read_timeout      = 60
      origin_keepalive_timeout = 5
    }
  }

  default_cache_behavior {
    target_origin_id           = "frontend"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = data.aws_cloudfront_cache_policy.optimized.id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.spa_fallback.arn
    }
  }

  # site.json five minutes, media immutable (set by the origin); the publisher invalidates
  # site.json on every change, so a new version is visible at once.
  ordered_cache_behavior {
    path_pattern               = "/published/*"
    target_origin_id           = "published"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = data.aws_cloudfront_cache_policy.optimized.id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id
  }

  ordered_cache_behavior {
    path_pattern               = "/api/public/*"
    target_origin_id           = "backend"
    viewer_protocol_policy     = "https-only"
    allowed_methods            = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = data.aws_cloudfront_cache_policy.disabled.id
    origin_request_policy_id   = data.aws_cloudfront_origin_request_policy.all_viewer_except_host.id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  # Every portfolio is its own website: <name>.<portfolio_domain> (main.jsx reads the name
  # from the host). The bare domain is not served here, or it would open the builder.
  aliases = var.portfolio_domain == "" ? [] : ["*.${var.portfolio_domain}"]

  viewer_certificate {
    cloudfront_default_certificate = var.portfolio_domain == ""
    acm_certificate_arn            = var.portfolio_domain == "" ? null : aws_acm_certificate_validation.portfolios[0].certificate_arn
    ssl_support_method             = var.portfolio_domain == "" ? null : "sni-only"
    minimum_protocol_version       = var.portfolio_domain == "" ? null : "TLSv1.2_2021"
  }

  tags = {
    Name = "${local.name_prefix}-portfolios"
  }
}

# The domain's DNS is outside AWS (Cloudflare), so Terraform cannot write the validation
# record: it is in the portfolio_dns_records output, and the validation below waits for it.
resource "aws_acm_certificate" "portfolios" {
  count             = var.portfolio_domain == "" ? 0 : 1
  domain_name       = "*.${var.portfolio_domain}"
  validation_method = "DNS"

  lifecycle {
    create_before_destroy = true
  }

  tags = {
    Name = "${local.name_prefix}-portfolios"
  }
}

resource "aws_acm_certificate_validation" "portfolios" {
  count           = length(aws_acm_certificate.portfolios)
  certificate_arn = aws_acm_certificate.portfolios[0].arn
}
