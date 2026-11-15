output "protected_platform_distribution_arns" {
  description = "Explicit platform CloudFront deny inventory used by this plan."
  value       = sort(tolist(var.protected_platform_distribution_arns))
}

output "preview_vpc_id" {
  value = aws_vpc.preview.id
}

output "preview_public_subnet_ids" {
  value = aws_subnet.preview_public[*].id
}

output "preview_state_table_name" {
  value = aws_dynamodb_table.preview_state.name
}

output "deployment_queue_url" {
  value = aws_sqs_queue.deployment.id
}

output "deployment_dlq_url" {
  value = aws_sqs_queue.deployment_dlq.id
}

output "preview_ecr_repository_url" {
  value = aws_ecr_repository.previews.repository_url
}

output "preview_codebuild_project_name" {
  value = aws_codebuild_project.preview.name
}

output "deployment_worker_function_name" {
  value = aws_lambda_function.deployment_worker.function_name
}

output "build_result_function_name" {
  value = aws_lambda_function.build_result.function_name
}

output "runtime_policy_parameter_name" {
  value = aws_ssm_parameter.runtime_policy.name
}

output "ecs_cluster_arn" {
  value = aws_ecs_cluster.previews.arn
}

output "preview_task_execution_role_arn" {
  value = aws_iam_role.preview_task_execution.arn
}

output "preview_task_role_arn" {
  value = aws_iam_role.preview_task.arn
}

output "preview_runtime_control_policy_arn" {
  value = aws_iam_policy.preview_runtime_control.arn
}

output "preview_task_log_group_name" {
  value = aws_cloudwatch_log_group.preview_tasks.name
}

output "ecs_task_state_function_name" {
  value = aws_lambda_function.ecs_task_state.function_name
}

output "runtime_reconciler_function_name" {
  value = aws_lambda_function.runtime_reconciler.function_name
}

output "domain_lifecycle_function_name" {
  value = aws_lambda_function.domain_lifecycle.function_name
}

output "project_domain_capacity_alarm_name" {
  value = aws_cloudwatch_metric_alarm.project_domain_capacity.alarm_name
}

output "preview_alb_arn" {
  value = aws_lb.preview.arn
}

output "preview_alb_dns_name" {
  value = aws_lb.preview.dns_name
}

output "preview_alb_security_group_id" {
  value = aws_security_group.preview_alb.id
}

output "preview_task_security_group_id" {
  value = aws_security_group.preview_tasks.id
}

output "preview_http_listener_arn" {
  value = aws_lb_listener.preview_http.arn
}
