param(
    [Parameter(Mandatory=$true)][string]$TerraformPath,
    [Parameter(Mandatory=$true)][string]$TerraformDataDirectory,
    [Parameter(Mandatory=$true)][string]$ControlApiPackage,
    [string]$Profile = 'livefolio-infra'
)
$ErrorActionPreference = 'Stop'
$taskRoot = (Resolve-Path "$PSScriptRoot/../..").Path
$taskOutput = Join-Path $taskRoot 'docs/reviews/iam-simulation-policies.json'
$taskOriginalData = $env:TF_DATA_DIR
$taskOriginalProfile = $env:AWS_PROFILE
$taskOriginalAccess = $env:AWS_ACCESS_KEY_ID
$taskOriginalSecret = $env:AWS_SECRET_ACCESS_KEY
$taskOriginalToken = $env:AWS_SESSION_TOKEN

function Assert-TerraformSuccess([string]$Operation) {
    if ($LASTEXITCODE -ne 0) { throw "$Operation failed" }
}

try {
    $taskCredentials = aws configure export-credentials --profile $Profile --format process | ConvertFrom-Json
    if (-not $taskCredentials.AccessKeyId) { throw 'No active AWS session' }
    $env:AWS_ACCESS_KEY_ID = $taskCredentials.AccessKeyId
    $env:AWS_SECRET_ACCESS_KEY = $taskCredentials.SecretAccessKey
    $env:AWS_SESSION_TOKEN = $taskCredentials.SessionToken
    Remove-Item Env:AWS_PROFILE -ErrorAction SilentlyContinue
    $env:TF_DATA_DIR = $TerraformDataDirectory
    $taskFilter = Join-Path 'tests' 'iam_render.tftest.hcl'
    # This test contains command=plan only. Terraform test uses isolated test
    # state, and no simulated AWS resource is ever created.
    $taskLines = & $TerraformPath "-chdir=$PSScriptRoot" test -no-color -verbose -json "-filter=$taskFilter" "-var=control_api_package_path=$ControlApiPackage"
    Assert-TerraformSuccess 'Representative-ARN plan'
    $taskEvents = @($taskLines | ForEach-Object { $_ | ConvertFrom-Json -Depth 100 })
    $taskSummary = ($taskEvents | Where-Object type -eq 'test_summary').test_summary
    if ($taskSummary.passed -ne 2 -or $taskSummary.failed -ne 0 -or $taskSummary.errored -ne 0) { throw 'Expected two successful plan-only tests, including the unconfirmed-inventory rejection' }
    $taskPlan = ($taskEvents | Where-Object { $_.type -eq 'test_plan' -and $_.'@testrun' -eq 'render_iam' }).test_plan
    $taskDocuments = @{}
    foreach ($taskChange in $taskPlan.resource_changes | Where-Object type -eq 'aws_iam_policy_document') {
        if (($taskChange.change.after_unknown.statement | ConvertTo-Json -Depth 100 -Compress) -match '(?<![a-zA-Z"])true(?![a-zA-Z"])') {
            throw "Unresolved policy inputs: $($taskChange.address)"
        }
        $taskName = $taskChange.address.Split('.')[-1]
        $taskDocuments[$taskName] = $taskChange.change.after | Select-Object statement,version,policy_id,source_policy_documents,override_policy_documents
    }
    $taskOutputExpressions = @{}
    foreach ($taskName in $taskDocuments.Keys) { $taskOutputExpressions[$taskName] = ('${data.aws_iam_policy_document.' + $taskName + '.json}') }
    $taskModule = @{
        terraform=@{required_providers=@{aws=@{source='hashicorp/aws';version='6.73.0'}}}
        provider=@{aws=@{region='us-east-1';skip_credentials_validation=$true;skip_requesting_account_id=$true;skip_metadata_api_check=$true;access_key='verification-placeholder';secret_key='verification-placeholder'}}
        data=@{aws_iam_policy_document=$taskDocuments}
        output=@{policies=@{value=$taskOutputExpressions}}
    }
    $taskRender = Join-Path ([IO.Path]::GetTempPath()) ('livefolio-iam-render-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $taskRender | Out-Null
    $taskModule | ConvertTo-Json -Depth 100 | Set-Content -LiteralPath (Join-Path $taskRender 'main.tf.json') -Encoding utf8
    # Reuse the actual boundary expression; substitute only representative ARN
    # bindings. The AWS provider itself renders every final policy document.
    $taskBoundary = Get-Content -LiteralPath "$PSScriptRoot/secrets.tf" -Raw
    $taskBoundary = $taskBoundary.Replace('resource "aws_iam_policy" "project_execution_boundary"', 'output "boundary"')
    $taskBoundary = $taskBoundary -replace '(?m)^\s*name\s*=.*$', '' -replace '\bpolicy\s*=', 'value ='
    $taskBoundary = $taskBoundary.Replace('data.aws_caller_identity.current.account_id', 'var.account_id').Replace('aws_cloudwatch_log_group.preview_tasks.arn','var.log_group_arn')
    $taskBoundary += @'

variable "aws_region" { default = "us-east-1" }
variable "environment" { default = "dev" }
variable "account_id" { default = "750544086628" }
variable "log_group_arn" { default = "arn:aws:logs:us-east-1:750544086628:log-group:/livefolio/dev/preview-tasks" }
'@
    $taskBoundary | Set-Content -LiteralPath (Join-Path $taskRender 'boundary.tf') -Encoding utf8
    Remove-Item Env:TF_DATA_DIR -ErrorAction SilentlyContinue
    & $TerraformPath "-chdir=$taskRender" init -backend=false -input=false "-plugin-dir=$TerraformDataDirectory/providers" | Out-Null
    Assert-TerraformSuccess 'Local provider initialization'
    & $TerraformPath "-chdir=$taskRender" plan -input=false -lock=false -no-color '-out=render.tfplan' | Out-Null
    Assert-TerraformSuccess 'Local data-only policy rendering'
    $taskRendered = & $TerraformPath "-chdir=$taskRender" show -json render.tfplan | ConvertFrom-Json -Depth 100
    Assert-TerraformSuccess 'Policy output extraction'
    if (@($taskRendered.resource_changes | Where-Object mode -eq 'managed').Count) { throw 'Data-only renderer unexpectedly contains managed resources' }
    $taskPolicies = @{}
    foreach ($taskProperty in $taskRendered.planned_values.outputs.policies.value.PSObject.Properties) {
        $taskPolicies[$taskProperty.Name] = $taskProperty.Value | ConvertFrom-Json -Depth 100
    }
    $taskPolicies['project_execution_boundary'] = $taskRendered.planned_values.outputs.boundary.value | ConvertFrom-Json -Depth 100
    $taskPolicies['control_api'] = ($taskPlan.resource_changes | Where-Object address -eq 'aws_iam_role_policy.control_api').change.after.policy | ConvertFrom-Json -Depth 100
    $taskPolicies['backend_invocation'] = $taskPlan.output_changes.backend_invocation_policy.after | ConvertFrom-Json -Depth 100
    $taskHashes = @{}
    foreach ($taskFile in @('workers.tf','ecs.tf','secrets.tf','api.tf','build.tf','variables.tf','outputs.tf','tests/iam_render.tftest.hcl')) { $taskHashes[$taskFile] = (Get-FileHash -LiteralPath "$PSScriptRoot/$taskFile" -Algorithm SHA256).Hash }
    @{description='Terraform-derived policies with representative computed ARNs only; no deployed role is assumed.';account='750544086628';region='us-east-1';source_sha256=$taskHashes;protected_platform_distribution_arns=$taskPlan.output_changes.protected_platform_distribution_arns.after;policies=$taskPolicies} |
        ConvertTo-Json -Depth 100 | Set-Content -LiteralPath $taskOutput -Encoding utf8
    Write-Output "Rendered $($taskPolicies.Count) Terraform policies for read-only IAM simulations."
}
finally {
    $env:TF_DATA_DIR = $taskOriginalData
    $env:AWS_PROFILE = $taskOriginalProfile
    $env:AWS_ACCESS_KEY_ID = $taskOriginalAccess
    $env:AWS_SECRET_ACCESS_KEY = $taskOriginalSecret
    $env:AWS_SESSION_TOKEN = $taskOriginalToken
}
