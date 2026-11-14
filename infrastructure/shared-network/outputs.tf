output "vpc_id" {
  value = aws_vpc.shared.id
}

output "public_subnet_ids" {
  value = aws_subnet.public[*].id
}

output "private_subnet_ids" {
  value = aws_subnet.private[*].id
}

output "shared_alb_arn" {
  value = aws_lb.shared.arn
}

output "shared_alb_dns_name" {
  value = aws_lb.shared.dns_name
}

output "shared_alb_zone_id" {
  value = aws_lb.shared.zone_id
}

output "alb_security_group_id" {
  value = aws_security_group.alb.id
}

output "preview_task_security_group_id" {
  value = aws_security_group.preview_tasks.id
}

output "http_listener_arn" {
  value = aws_lb_listener.http.arn
}

output "preview_slots" {
  value = [
    for index, distribution in aws_cloudfront_distribution.preview_slot : {
      slot_id = format("slot-%02d", index + 1)
      domain  = distribution.domain_name
    }
  ]
}
