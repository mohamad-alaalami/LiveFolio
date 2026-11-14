resource "aws_ecs_cluster" "previews" {
  name = local.name

  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_cloudwatch_log_group" "preview_tasks" {
  name              = "/livefolio/${var.environment}/preview-tasks"
  retention_in_days = var.log_retention_days
}

data "aws_iam_policy_document" "ecs_tasks_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "preview_task_execution" {
  name               = "${local.name}-task-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}

data "aws_iam_policy_document" "preview_task_execution" {
  statement {
    sid       = "PullPreviewImages"
    effect    = "Allow"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid    = "ReadPreviewImageLayers"
    effect = "Allow"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:BatchGetImage",
      "ecr:GetDownloadUrlForLayer"
    ]
    resources = [aws_ecr_repository.previews.arn]
  }

  statement {
    sid    = "WritePreviewLogs"
    effect = "Allow"
    actions = [
      "logs:CreateLogStream",
      "logs:PutLogEvents"
    ]
    resources = ["${aws_cloudwatch_log_group.preview_tasks.arn}:*"]
  }

}

resource "aws_iam_role_policy" "preview_task_execution" {
  name   = "preview-task-execution"
  role   = aws_iam_role.preview_task_execution.id
  policy = data.aws_iam_policy_document.preview_task_execution.json
}

resource "aws_iam_role" "preview_task" {
  name               = "${local.name}-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}

data "aws_iam_policy_document" "preview_runtime_control" {
  statement {
    sid    = "ControlPreviewTasks"
    effect = "Allow"
    actions = [
      "ecs:DescribeTasks",
      "ecs:ListTasks",
      "ecs:RegisterTaskDefinition",
      "ecs:RunTask",
      "ecs:StopTask",
      "ecs:TagResource"
    ]
    resources = ["*"]
  }

  statement {
    sid       = "PassPreviewRoles"
    effect    = "Allow"
    actions   = ["iam:PassRole"]
    resources = [aws_iam_role.preview_task_execution.arn, aws_iam_role.preview_task.arn]
    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_policy" "preview_runtime_control" {
  name   = "${local.name}-runtime-control"
  policy = data.aws_iam_policy_document.preview_runtime_control.json
}
