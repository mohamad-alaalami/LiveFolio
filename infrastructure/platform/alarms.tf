# Essential alarms. Each answers one question: is the site up, is the database healthy,
# is the host running, is the application failing. All notify one SNS topic.
#
# The topic has no subscriber until var.alarm_email is set (the owner then has to click
# the confirmation link in the email). The topic is not KMS-encrypted: CloudWatch alarms
# cannot publish to a topic that uses the AWS-managed SNS key, and the messages hold
# only alarm names and metric values.

resource "aws_sns_topic" "alarms" {
  name = "${local.name_prefix}-alarms"
}

resource "aws_sns_topic_subscription" "alarm_email" {
  count = var.alarm_email == "" ? 0 : 1

  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = var.alarm_email
}

# --- Application errors. api_errors.py logs one JSON line per unhandled error with
# the event name livefolio_request_error (the same text monitoring.py filters on). ---

resource "aws_cloudwatch_log_metric_filter" "backend_errors" {
  name           = "${local.name_prefix}-backend-errors"
  log_group_name = aws_cloudwatch_log_group.backend.name
  pattern        = "\"livefolio_request_error\""

  metric_transformation {
    name          = "BackendRequestErrors"
    namespace     = "LiveFolio/${var.environment}"
    value         = "1"
    default_value = "0"
  }
}

resource "aws_cloudwatch_metric_alarm" "backend_errors" {
  alarm_name          = "${local.name_prefix}-backend-errors"
  alarm_description   = "The backend logged 5 or more unhandled request errors in 5 minutes"
  namespace           = "LiveFolio/${var.environment}"
  metric_name         = "BackendRequestErrors"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 5
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]

  depends_on = [aws_cloudwatch_log_metric_filter.backend_errors]
}

# --- Background workers. They log one fixed event name when they cannot run (never a
# message or payload): publish_worker_unavailable / publish_retry (publishing),
# preview_sync_unavailable / preview_sync_retry (preview coordination). ---

resource "aws_cloudwatch_log_metric_filter" "worker_trouble" {
  name           = "${local.name_prefix}-worker-trouble"
  log_group_name = aws_cloudwatch_log_group.backend.name
  pattern        = "?publish_worker_unavailable ?preview_sync_unavailable"

  metric_transformation {
    name          = "BackgroundWorkerUnavailable"
    namespace     = "LiveFolio/${var.environment}"
    value         = "1"
    default_value = "0"
  }
}

resource "aws_cloudwatch_metric_alarm" "worker_trouble" {
  alarm_name          = "${local.name_prefix}-worker-unavailable"
  alarm_description   = "The publishing or preview-sync worker could not reach the database or a service 3 times in 5 minutes"
  namespace           = "LiveFolio/${var.environment}"
  metric_name         = "BackgroundWorkerUnavailable"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 3
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]

  depends_on = [aws_cloudwatch_log_metric_filter.worker_trouble]
}

# --- The site, as users see it ---

resource "aws_cloudwatch_metric_alarm" "site_5xx" {
  alarm_name          = "${local.name_prefix}-site-5xx"
  alarm_description   = "More than 5 percent of CloudFront responses were 5xx for 10 minutes"
  namespace           = "AWS/CloudFront"
  metric_name         = "5xxErrorRate"
  dimensions          = { DistributionId = aws_cloudfront_distribution.site.id, Region = "Global" }
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 2
  threshold           = 5
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
}

# --- The host ---

resource "aws_cloudwatch_metric_alarm" "backend_instance_status" {
  alarm_name          = "${local.name_prefix}-backend-instance-status"
  alarm_description   = "The backend instance failed its instance status check (operating system or network)"
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_Instance"
  dimensions          = { InstanceId = aws_instance.backend.id }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 3
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_metric_alarm" "backend_cpu_credits" {
  alarm_name          = "${local.name_prefix}-backend-cpu-credits"
  alarm_description   = "The backend's CPU credit balance is nearly empty, so the instance will be throttled"
  namespace           = "AWS/EC2"
  metric_name         = "CPUCreditBalance"
  dimensions          = { InstanceId = aws_instance.backend.id }
  statistic           = "Minimum"
  period              = 300
  evaluation_periods  = 3
  threshold           = 20
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
}

# --- The database ---

resource "aws_cloudwatch_metric_alarm" "database_cpu" {
  alarm_name          = "${local.name_prefix}-database-cpu"
  alarm_description   = "Database CPU above 80 percent for 15 minutes"
  namespace           = "AWS/RDS"
  metric_name         = "CPUUtilization"
  dimensions          = { DBInstanceIdentifier = aws_db_instance.main.identifier }
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 3
  threshold           = 80
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_metric_alarm" "database_storage" {
  alarm_name          = "${local.name_prefix}-database-storage"
  alarm_description   = "Less than 3 GiB of database storage left"
  namespace           = "AWS/RDS"
  metric_name         = "FreeStorageSpace"
  dimensions          = { DBInstanceIdentifier = aws_db_instance.main.identifier }
  statistic           = "Minimum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 3 * 1024 * 1024 * 1024
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_metric_alarm" "database_memory" {
  alarm_name          = "${local.name_prefix}-database-memory"
  alarm_description   = "Less than 100 MiB of database memory free for 15 minutes"
  namespace           = "AWS/RDS"
  metric_name         = "FreeableMemory"
  dimensions          = { DBInstanceIdentifier = aws_db_instance.main.identifier }
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 3
  threshold           = 100 * 1024 * 1024
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
}
