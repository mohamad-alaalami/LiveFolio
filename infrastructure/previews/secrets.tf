# Caps project ECS execution roles only; never changes deployment credentials.
resource "aws_iam_policy" "project_execution_boundary" {
  name = "${local.name}-project-execution-boundary"
  policy = jsonencode({ Version = "2012-10-17", Statement = concat(
    [for statement in jsondecode(data.aws_iam_policy_document.preview_task_execution.json).Statement : merge(statement, {
      Resource = statement.Sid == "WritePreviewLogs" ? [
        "${aws_cloudwatch_log_group.preview_tasks.arn}:log-stream:project/$${aws:PrincipalTag/ProjectId}/*",
        "${aws_cloudwatch_log_group.preview_tasks.arn}:log-stream:proxy/$${aws:PrincipalTag/ProjectId}/*"
      ] : flatten([statement.Resource])
    })],
    [{ Effect = "Allow", Action = "secretsmanager:GetSecretValue",
    Resource = "arn:aws:secretsmanager:${var.aws_region}:${data.aws_caller_identity.current.account_id}:secret:/livefolio/${var.environment}/previews/projects/$${aws:PrincipalTag/ProjectId}/runtime-*" }]
  ) })
}
