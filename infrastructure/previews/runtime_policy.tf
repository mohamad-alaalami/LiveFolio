resource "aws_ssm_parameter" "runtime_policy" {
  name = "/${var.project_name}/${var.environment}/previews/runtime-policy"
  type = "String"
  value = jsonencode({
    activationMode                   = "PREWARM_ALL"
    prewarmProjectCount              = 3
    maxRunningContainersPerPortfolio = 5
    allowActiveOverflow              = true
    idleTimeoutMinutes               = 10
    replacementPolicy                = "INACTIVE_LRU"
    heartbeatIntervalSeconds         = 30
    sessionExpirationSeconds         = 90
    startupTimeoutSeconds            = 180
  })

  lifecycle {
    # The authorized admin API owns the value after Terraform creates it.
    ignore_changes = [value]
  }
}
