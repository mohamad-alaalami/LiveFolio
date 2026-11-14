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
