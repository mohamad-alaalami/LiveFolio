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
  vpc_id      = aws_vpc.preview.id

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
  vpc_id      = aws_vpc.preview.id

  ingress {
    description     = "Dynamic application ports from the preview ALB only"
    from_port       = 65534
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
  subnets            = aws_subnet.preview_public[*].id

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

# Individual distributions are intentionally created asynchronously by the
# domain lifecycle Lambda, not as Terraform resources. Terraform owns the
# worker, its least-privilege permissions, schedule, metric, and quota alarm.
