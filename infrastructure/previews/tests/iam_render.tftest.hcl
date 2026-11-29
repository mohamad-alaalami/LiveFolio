# Representative computed ARNs only. Policy expressions use the real AWS provider.
# This file has no apply run and never creates AWS resources.

override_resource {
  target          = aws_dynamodb_table.preview_state
  override_during = plan
  values = {
    arn = "arn:aws:dynamodb:us-east-1:750544086628:table/livefolio-dev-previews-state"
  }
}

override_resource {
  target          = aws_sqs_queue.deployment
  override_during = plan
  values = {
    arn = "arn:aws:sqs:us-east-1:750544086628:livefolio-dev-previews-deployment"
  }
}

override_resource {
  target          = aws_codebuild_project.preview
  override_during = plan
  values = {
    arn = "arn:aws:codebuild:us-east-1:750544086628:project/livefolio-dev-previews-build"
  }
}

override_resource {
  target          = aws_ecr_repository.previews
  override_during = plan
  values = {
    arn = "arn:aws:ecr:us-east-1:750544086628:repository/livefolio-dev-previews-images"
  }
}

override_resource {
  target          = aws_ecs_cluster.previews
  override_during = plan
  values = {
    arn  = "arn:aws:ecs:us-east-1:750544086628:cluster/livefolio-dev-previews"
    name = "livefolio-dev-previews"
  }
}

override_resource {
  target          = aws_ssm_parameter.runtime_policy
  override_during = plan
  values = {
    arn = "arn:aws:ssm:us-east-1:750544086628:parameter/livefolio/dev/previews/runtime-policy"
  }
}

override_resource {
  target          = aws_lb_listener.preview_http
  override_during = plan
  values = {
    arn = "arn:aws:elasticloadbalancing:us-east-1:750544086628:listener/app/livefolio-dev-previews-alb/1111111111111111/2222222222222222"
  }
}

override_resource {
  target          = aws_iam_role.preview_task_execution
  override_during = plan
  values = {
    arn = "arn:aws:iam::750544086628:role/livefolio-dev-previews-task-execution"
  }
}

override_resource {
  target          = aws_iam_role.preview_task
  override_during = plan
  values = {
    arn = "arn:aws:iam::750544086628:role/livefolio-dev-previews-task"
  }
}

override_resource {
  target          = aws_iam_policy.project_execution_boundary
  override_during = plan
  values = {
    arn = "arn:aws:iam::750544086628:policy/livefolio-dev-previews-project-execution-boundary"
  }
}

override_resource {
  target          = aws_apigatewayv2_api.preview
  override_during = plan
  values = {
    execution_arn = "arn:aws:execute-api:us-east-1:750544086628:prv123test0"
  }
}

override_resource {
  target          = aws_cloudwatch_log_group.codebuild
  override_during = plan
  values = {
    arn = "arn:aws:logs:us-east-1:750544086628:log-group:/livefolio/dev/codebuild"
  }
}

override_resource {
  target          = aws_cloudwatch_log_group.preview_tasks
  override_during = plan
  values = {
    arn = "arn:aws:logs:us-east-1:750544086628:log-group:/livefolio/dev/preview-tasks"
  }
}

override_resource {
  target          = aws_cloudwatch_log_group.deployment_worker
  override_during = plan
  values = {
    arn = "arn:aws:logs:us-east-1:750544086628:log-group:/livefolio/dev/deployment-worker"
  }
}

override_resource {
  target          = aws_cloudwatch_log_group.build_result
  override_during = plan
  values = {
    arn = "arn:aws:logs:us-east-1:750544086628:log-group:/livefolio/dev/build-result"
  }
}

override_resource {
  target          = aws_cloudwatch_log_group.ecs_task_state
  override_during = plan
  values = {
    arn = "arn:aws:logs:us-east-1:750544086628:log-group:/livefolio/dev/ecs-task-state"
  }
}

override_resource {
  target          = aws_cloudwatch_log_group.runtime_reconciler
  override_during = plan
  values = {
    arn = "arn:aws:logs:us-east-1:750544086628:log-group:/livefolio/dev/runtime-reconciler"
  }
}

override_resource {
  target          = aws_cloudwatch_log_group.domain_lifecycle
  override_during = plan
  values = {
    arn = "arn:aws:logs:us-east-1:750544086628:log-group:/livefolio/dev/domain-lifecycle"
  }
}

override_resource {
  target          = aws_cloudwatch_log_group.control_api
  override_during = plan
  values = {
    arn = "arn:aws:logs:us-east-1:750544086628:log-group:/livefolio/dev/control-api"
  }
}

run "render_iam" {
  command = plan
  variables {
    aws_region                                = "us-east-1"
    protected_platform_distribution_arns      = ["arn:aws:cloudfront::750544086628:distribution/EPLATFORMTEST"]
    platform_distribution_inventory_confirmed = true
  }
  assert {
    condition     = length(data.aws_iam_policy_document.domain_lifecycle.statement) > 0
    error_message = "IAM policy rendering must produce concrete statements."
  }
  assert {
    condition     = aws_ecs_task_definition.demo_video.task_role_arn == null || aws_ecs_task_definition.demo_video.task_role_arn == ""
    error_message = "The recorder must use per-job signed URLs, never ambient AWS credentials."
  }
  assert {
    condition     = aws_sfn_state_machine.demo_video["film"].type == "STANDARD" && aws_cloudwatch_log_group.demo_video.retention_in_days == 14
    error_message = "Video runs need Standard orchestration and short log retention."
  }
  assert {
    condition     = aws_s3_bucket_public_access_block.demo_video.block_public_policy && aws_s3_bucket_public_access_block.demo_video.restrict_public_buckets
    error_message = "Unaccepted videos must stay private."
  }
}

run "reject_unconfirmed_inventory" {
  command = plan
  variables {
    aws_region                                = "us-east-1"
    protected_platform_distribution_arns      = []
    platform_distribution_inventory_confirmed = false
  }
  expect_failures = [aws_iam_role.domain_lifecycle]
}
