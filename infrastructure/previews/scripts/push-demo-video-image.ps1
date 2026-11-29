<#
.SYNOPSIS
  Build the AI demo video recorder (apps/demo-video) and push it to its ECR repository.

.DESCRIPTION
  Run only after the previews stack has been applied (it creates the repository) and you
  have approved a deployment: pushing an image changes real AWS resources (ECR storage is
  billed). It does not touch Terraform state.

  The tag is the short commit of the checked-out code, so a tag always names the same
  recorder. ECR tags are immutable: pushing a tag that already exists is skipped.

  The previews task definition runs the tag in `demo_video_image_tag` (dev.tfvars). Set it
  to the tag this script prints, then plan and apply the previews stack. Filming only runs
  when an owner asks for a video, so the order of the push and the apply does not matter as
  long as both are done before the feature is used.

.EXAMPLE
  .\infrastructure\previews\scripts\push-demo-video-image.ps1 -Profile livefolio
#>
[CmdletBinding()]
param(
    [string]$Profile = "livefolio",
    [string]$Region = "us-east-1",
    [string]$Tag,
    [switch]$AllowDirty
)

$ErrorActionPreference = "Stop"
$repoRoot = (git rev-parse --show-toplevel).Trim()
$previews = Join-Path $repoRoot "infrastructure/previews"
$source = Join-Path $repoRoot "apps/demo-video"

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
    if (-not $AllowDirty -and (git status --porcelain -- apps/demo-video)) {
        throw "apps/demo-video has uncommitted changes. Commit them, or pass -Tag and -AllowDirty."
    }
    $Tag = (git rev-parse --short=12 HEAD).Trim()
}
if ($Tag -notmatch '^[A-Za-z0-9_.-]{1,128}$') { throw "Invalid tag '$Tag'." }

$env:AWS_PROFILE = $Profile
$env:AWS_DEFAULT_REGION = $Region

Push-Location $previews
try { $repository = (terraform output -raw demo_video_repository_url).Trim() }
finally { Pop-Location }
if (-not $repository) { throw "Apply the previews stack first: it creates the recorder repository." }
$registry = $repository.Split("/")[0]

$ErrorActionPreference = "Continue"
$existing = aws ecr describe-images --repository-name ($repository.Split("/", 2)[1]) `
    --image-ids imageTag=$Tag --query "imageDetails[0].imageTags" --output text 2>$null
$alreadyPushed = ($LASTEXITCODE -eq 0 -and $existing)
$ErrorActionPreference = "Stop"

if ($alreadyPushed) {
    Write-Host "Recorder tag $Tag already exists in ECR; skipping build and push."
}
else {
    Write-Host "Building $repository`:$Tag (linux/amd64)"
    Invoke-Native docker @("build", "--platform", "linux/amd64", "-t", "${repository}:$Tag", $source)
    # Same approach as deploy-backend.ps1: Docker Desktop's Windows credential helper cannot
    # store an ECR token, so the push reads it from a throw-away Docker config.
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

Write-Host ""
Write-Host "Recorder image: ${repository}:$Tag"
Write-Host "Set demo_video_image_tag = `"$Tag`" in infrastructure/previews/dev.tfvars, then plan and apply the previews stack."
