<#
.SYNOPSIS
  Build the backend image, push it to ECR and roll the backend host to it.

.DESCRIPTION
  Run only after the platform stack that creates the ECR repository and the backend host
  has been applied and you have approved a deployment. It changes real AWS resources:
  it pushes an image (ECR storage is billed), overwrites the image-tag parameter and
  restarts the service on the host. It does not touch Terraform state.

  The image tag is the git commit, so a tag always names the same code. ECR tags are
  immutable: pushing a commit that is already in the repository is skipped.

  Steps: build (linux/amd64) -> push -> set the image-tag parameter -> restart the
  service through Session Manager -> wait for GET /health on the host.

.EXAMPLE
  .\infrastructure\platform\scripts\deploy-backend.ps1 -Profile livefolio
#>
[CmdletBinding()]
param(
    [string]$Profile = "livefolio",
    [string]$Region = "us-east-1",
    [string]$Environment = "dev",
    # Tag to deploy. Defaults to the short commit of the checked-out code; the working
    # tree must be clean so the tag really describes what is in the image.
    [string]$Tag,
    [switch]$AllowDirty
)

$ErrorActionPreference = "Stop"
$repoRoot = (git rev-parse --show-toplevel).Trim()
$platform = Join-Path $repoRoot "infrastructure/platform"

function Invoke-Native {
    param([string]$Command, [string[]]$Arguments)
    # Windows PowerShell 5.1 turns a native command's stderr (docker prints progress there)
    # into an error record when ErrorActionPreference is Stop, so only the exit code decides.
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $Command @Arguments 2>&1 | ForEach-Object { "$_" } | Write-Host
    $code = $LASTEXITCODE
    $ErrorActionPreference = $previous
    if ($code -ne 0) { throw "$Command failed with exit code $code" }
}

if (-not $Tag) {
    if (-not $AllowDirty -and (git status --porcelain -- apps/api)) {
        throw "apps/api has uncommitted changes. Commit them, or pass -Tag and -AllowDirty."
    }
    $Tag = (git rev-parse --short=12 HEAD).Trim()
}
if ($Tag -notmatch '^[A-Za-z0-9_.-]{1,128}$' -or $Tag -eq "unset") { throw "Invalid tag '$Tag'." }

$env:AWS_PROFILE = $Profile
$env:AWS_DEFAULT_REGION = $Region

# Values come from Terraform outputs, so nothing about the account is written here.
Push-Location $platform
try {
    $repository = (terraform output -raw backend_ecr_repository_url).Trim()
    $instance = (terraform output -raw backend_instance_id).Trim()
    $configPath = (terraform output -raw backend_config_ssm_path).Trim()
}
finally { Pop-Location }
$registry = $repository.Split("/")[0]

# A missing image makes the CLI exit non-zero with a message on stderr; that is the normal
# "not pushed yet" answer, so errors must not stop the script here (Windows PowerShell 5.1
# turns native stderr into an error record when ErrorActionPreference is Stop).
$ErrorActionPreference = "Continue"
$existing = aws ecr describe-images --repository-name ($repository.Split("/", 2)[1]) `
    --image-ids imageTag=$Tag --query "imageDetails[0].imageTags" --output text 2>$null
$alreadyPushed = ($LASTEXITCODE -eq 0 -and $existing)
$ErrorActionPreference = "Stop"

if ($alreadyPushed) {
    Write-Host "Image tag $Tag already exists in ECR; skipping build and push."
}
else {
    Write-Host "Building $repository`:$Tag (linux/amd64)"
    Invoke-Native docker @("build", "--platform", "linux/amd64", "-t", "${repository}:$Tag", (Join-Path $repoRoot "apps/api"))
    # Docker Desktop's Windows credential helper cannot store an ECR token ("The stub received
    # bad data"), so no login command is used. The push reads the registry credential from a
    # throw-away Docker config (a file with the token, deleted afterwards), which keeps the
    # token out of the credential store and out of the real Docker configuration.
    $token = (aws ecr get-login-password).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $token) { throw "ECR token request failed" }
    $auth = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("AWS:$token"))
    $dockerConfig = Join-Path ([IO.Path]::GetTempPath()) ("docker-ecr-" + [guid]::NewGuid())
    New-Item -ItemType Directory -Path $dockerConfig | Out-Null
    $previousConfig = $env:DOCKER_CONFIG
    try {
        (@{ auths = @{ $registry = @{ auth = $auth } } } | ConvertTo-Json -Depth 4) |
            Set-Content -Path (Join-Path $dockerConfig "config.json") -Encoding ascii
        $env:DOCKER_CONFIG = $dockerConfig
        Invoke-Native docker @("push", "${repository}:$Tag")
    }
    finally {
        $env:DOCKER_CONFIG = $previousConfig
        Remove-Item -Recurse -Force $dockerConfig -ErrorAction SilentlyContinue
    }
}

Write-Host "Pointing the backend at $Tag"
Invoke-Native aws @("ssm", "put-parameter", "--name", "$configPath/image-tag", "--type", "String", "--value", $Tag, "--overwrite")

Write-Host "Restarting the service on $instance"
$commandId = aws ssm send-command --instance-ids $instance --document-name AWS-RunShellScript `
    --parameters "commands=['systemctl restart livefolio-backend.service']" `
    --query Command.CommandId --output text
if ($LASTEXITCODE -ne 0) { throw "send-command failed" }

# The host pulls the image, runs migrations, starts the container, and /health answers
# once the application is up. Poll through Session Manager (the port is not public).
$deadline = (Get-Date).AddMinutes(8)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 20
    $probe = aws ssm send-command --instance-ids $instance --document-name AWS-RunShellScript `
        --parameters 'commands=["curl -fsS --max-time 5 http://127.0.0.1:8000/health"]' `
        --query Command.CommandId --output text
    Start-Sleep -Seconds 5
    $ErrorActionPreference = "Continue"
    $result = aws ssm get-command-invocation --command-id $probe --instance-id $instance `
        --query "[Status,StandardOutputContent]" --output text 2>$null
    $ErrorActionPreference = "Stop"
    if ($result -match "Success" -and $result -match '"status":"ok"') {
        Write-Host "Backend $Tag is healthy on $instance."
        return
    }
}
throw "The backend did not become healthy in 8 minutes. Check the log group (backend_log_group_name output) and 'systemctl status livefolio-backend' through Session Manager."
