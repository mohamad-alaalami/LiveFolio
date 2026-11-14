data "archive_file" "deployment_worker" {
  type        = "zip"
  source_file = "${path.module}/../../apps/preview/lambdas/deployment_worker.py"
  output_path = "${path.module}/.terraform/deployment_worker.zip"
}

data "archive_file" "build_result" {
  type        = "zip"
  source_file = "${path.module}/../../apps/preview/lambdas/build_result.py"
  output_path = "${path.module}/.terraform/build_result.zip"
}

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "deployment_worker" {
  name               = "${local.name}-deployment-worker"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

data "aws_iam_policy_document" "deployment_worker" {
  statement {
    sid    = "QueueConsumer"
    effect = "Allow"
    actions = [
      "sqs:ReceiveMessage",
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes"
    ]
    resources = [aws_sqs_queue.deployment.arn]
  }

  statement {
    sid       = "ReadAndUpdateJob"
    effect    = "Allow"
    actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.preview_state.arn]
  }

  statement {
    sid       = "StartPreviewBuild"
    effect    = "Allow"
    actions   = ["codebuild:StartBuild"]
    resources = [aws_codebuild_project.preview.arn]
  }

  statement {
    sid       = "WriteLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.deployment_worker.arn}:*"]
  }
}

resource "aws_iam_role_policy" "deployment_worker" {
  role   = aws_iam_role.deployment_worker.id
  policy = data.aws_iam_policy_document.deployment_worker.json
}

resource "aws_cloudwatch_log_group" "deployment_worker" {
  name              = "/livefolio/${var.environment}/deployment-worker"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "deployment_worker" {
  function_name    = "${local.name}-deployment-worker"
  role             = aws_iam_role.deployment_worker.arn
  handler          = "deployment_worker.handler"
  runtime          = "python3.12"
  filename         = data.archive_file.deployment_worker.output_path
  source_code_hash = data.archive_file.deployment_worker.output_base64sha256
  timeout          = 30
  memory_size      = 256

  environment {
    variables = {
      PREVIEW_STATE_TABLE    = aws_dynamodb_table.preview_state.name
      CODEBUILD_PROJECT_NAME = aws_codebuild_project.preview.name
    }
  }

  depends_on = [aws_cloudwatch_log_group.deployment_worker]
}

resource "aws_lambda_event_source_mapping" "deployment_worker" {
  event_source_arn                   = aws_sqs_queue.deployment.arn
  function_name                      = aws_lambda_function.deployment_worker.arn
  batch_size                         = 1
  maximum_batching_window_in_seconds = 0
  function_response_types            = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = 2
  }
}

resource "aws_iam_role" "build_result" {
  name               = "${local.name}-build-result"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

data "aws_iam_policy_document" "build_result" {
  statement {
    sid       = "ReadBuildResult"
    effect    = "Allow"
    actions   = ["codebuild:BatchGetBuilds"]
    resources = [aws_codebuild_project.preview.arn]
  }

  statement {
    sid       = "UpdateJob"
    effect    = "Allow"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.preview_state.arn]
  }

  statement {
    sid       = "WriteLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.build_result.arn}:*"]
  }
}

resource "aws_iam_role_policy" "build_result" {
  role   = aws_iam_role.build_result.id
  policy = data.aws_iam_policy_document.build_result.json
}

resource "aws_cloudwatch_log_group" "build_result" {
  name              = "/livefolio/${var.environment}/build-result"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "build_result" {
  function_name    = "${local.name}-build-result"
  role             = aws_iam_role.build_result.arn
  handler          = "build_result.handler"
  runtime          = "python3.12"
  filename         = data.archive_file.build_result.output_path
  source_code_hash = data.archive_file.build_result.output_base64sha256
  timeout          = 30
  memory_size      = 256

  environment {
    variables = {
      PREVIEW_STATE_TABLE = aws_dynamodb_table.preview_state.name
    }
  }

  depends_on = [aws_cloudwatch_log_group.build_result]
}

resource "aws_cloudwatch_event_rule" "build_result" {
  name = "${local.name}-build-result"
  event_pattern = jsonencode({
    source      = ["aws.codebuild"]
    detail-type = ["CodeBuild Build State Change"]
    detail = {
      project-name = [aws_codebuild_project.preview.name]
      build-status = ["SUCCEEDED", "FAILED", "FAULT", "STOPPED", "TIMED_OUT"]
    }
  })
}

resource "aws_cloudwatch_event_target" "build_result" {
  rule = aws_cloudwatch_event_rule.build_result.name
  arn  = aws_lambda_function.build_result.arn
}

resource "aws_lambda_permission" "eventbridge_build_result" {
  statement_id  = "AllowEventBridgeBuildResult"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.build_result.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.build_result.arn
}
