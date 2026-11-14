data "aws_ec2_managed_prefix_list" "cloudfront_origin_facing" {
  name = "com.amazonaws.global.cloudfront.origin-facing"
}

data "aws_cloudfront_cache_policy" "caching_disabled" {
  name = "Managed-CachingDisabled"
}

data "aws_cloudfront_origin_request_policy" "all_viewer" {
  name = "Managed-AllViewer"
}

resource "aws_security_group" "preview_alb" {
  name        = "${local.name}-alb"
  description = "Preview ALB traffic restricted to CloudFront origins"
  vpc_id      = var.vpc_id

  ingress {
    description     = "HTTP from CloudFront origin-facing network only"
    from_port       = 80
    to_port         = 80
    protocol        = "tcp"
    prefix_list_ids = [data.aws_ec2_managed_prefix_list.cloudfront_origin_facing.id]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "preview_tasks" {
  name        = "${local.name}-tasks"
  description = "Preview task traffic only from the preview ALB"
  vpc_id      = var.vpc_id

  ingress {
    description     = "Dynamic application ports from the preview ALB only"
    from_port       = 1
    to_port         = 65535
    protocol        = "tcp"
    security_groups = [aws_security_group.preview_alb.id]
  }

  egress {
    description = "Developer-provided APIs and public Internet dependencies"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_lb" "preview" {
  name               = substr("${local.name}-alb", 0, 32)
  internal           = false
  load_balancer_type = "application"
  security_groups    = [aws_security_group.preview_alb.id]
  subnets            = var.public_subnet_ids

  enable_deletion_protection = false
  drop_invalid_header_fields = true
}

resource "aws_lb_listener" "preview_http" {
  load_balancer_arn = aws_lb.preview.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type = "fixed-response"
    fixed_response {
      content_type = "application/json"
      message_body = "{\"detail\":\"route not found\"}"
      status_code  = "404"
    }
  }
}

# Review gate: this reusable pool must not be applied until the team approves a
# browser-origin isolation strategy for cookies, storage, and service workers.
resource "aws_cloudfront_distribution" "preview_slot" {
  count = var.preview_slot_count

  enabled         = true
  is_ipv6_enabled = true
  comment         = "LiveFolio preview ${format("slot-%02d", count.index + 1)}"
  price_class     = "PriceClass_100"

  origin {
    domain_name = aws_lb.preview.dns_name
    origin_id   = "preview-alb"

    custom_header {
      name  = "X-Livefolio-Slot"
      value = format("slot-%02d", count.index + 1)
    }

    custom_origin_config {
      http_port              = 80
      https_port             = 443
      origin_protocol_policy = "http-only"
      origin_ssl_protocols   = ["TLSv1.2"]
    }
  }

  default_cache_behavior {
    target_origin_id         = "preview-alb"
    viewer_protocol_policy   = "redirect-to-https"
    allowed_methods          = ["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"]
    cached_methods           = ["GET", "HEAD", "OPTIONS"]
    cache_policy_id          = data.aws_cloudfront_cache_policy.caching_disabled.id
    origin_request_policy_id = data.aws_cloudfront_origin_request_policy.all_viewer.id
    compress                 = true
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
    minimum_protocol_version       = "TLSv1.2_2021"
  }
}
