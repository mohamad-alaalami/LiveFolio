<#
.SYNOPSIS
  Build the frontend with the platform's Cognito settings and publish it to S3.

.DESCRIPTION
  Run only after the platform stack is applied and you have approved a frontend release.
  It changes real AWS resources: it uploads files to the frontend bucket and creates a
  CloudFront invalidation. It does not touch Terraform state.

  Values compiled into the build come from Terraform outputs (public, not secret):
  VITE_COGNITO_DOMAIN, VITE_COGNITO_CLIENT_ID, VITE_PORTFOLIO_SITE, VITE_PORTFOLIO_DOMAIN and
  VITE_BUILDER_SITE (the builder's one address; its other names redirect there).
  Each published portfolio is its own website, <name>.<portfolio_domain>; older addresses
  (/p/<name> on the builder, <portfolio_site_url>/<name>) redirect there.

  Cache rules: hashed files under /assets are immutable for a year; index.html and
  anything else is revalidated every time so a release is visible at once.

.EXAMPLE
  .\infrastructure\platform\scripts\deploy-frontend.ps1 -Profile livefolio
#>
[CmdletBinding()]
param(
    [string]$Profile = "livefolio",
    [string]$Region = "us-east-1"
)

$ErrorActionPreference = "Stop"
$repoRoot = (git rev-parse --show-toplevel).Trim()
$platform = Join-Path $repoRoot "infrastructure/platform"

function Invoke-Native {
    param([string]$Command, [string[]]$Arguments)
    # In PowerShell, npm resolves to npm.ps1. Calling that shim from this wrapper
    # can forward the wrapper's parameter names instead of the requested args.
    # npm.cmd is the native Windows entry point and preserves argument splatting.
    if ($Command -eq "npm") { $Command = "npm.cmd" }
    # Windows PowerShell 5.1 turns a native command's stderr (docker prints progress there)
    # into an error record when ErrorActionPreference is Stop, so only the exit code decides.
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $Command @Arguments 2>&1 | ForEach-Object { "$_" } | Write-Host
    $code = $LASTEXITCODE
    $ErrorActionPreference = $previous
    if ($code -ne 0) { throw "$Command failed with exit code $code" }
}

$env:AWS_PROFILE = $Profile
$env:AWS_DEFAULT_REGION = $Region

Push-Location $platform
try {
    $bucket = (terraform output -raw frontend_bucket_name).Trim()
    $distribution = (terraform output -raw site_distribution_id).Trim()
    $portfolioDistribution = (terraform output -raw portfolio_distribution_id).Trim()
    $env:VITE_PORTFOLIO_SITE = (terraform output -raw portfolio_site_url).Trim()
    $env:VITE_PORTFOLIO_DOMAIN = (terraform output -raw portfolio_domain).Trim()
    $env:VITE_BUILDER_SITE = (terraform output -raw site_url).Trim()
    $env:VITE_COGNITO_DOMAIN = (terraform output -raw cognito_managed_login_domain).Trim()
    $env:VITE_COGNITO_CLIENT_ID = (terraform output -raw cognito_app_client_id).Trim()
}
finally { Pop-Location }
# Published portfolios are static files under /published on the portfolio address.
$env:VITE_PUBLISHED_BASE = "/published"

Push-Location $repoRoot
try {
    Invoke-Native npm @("ci")
    Invoke-Native npm @("run", "build")
}
finally { Pop-Location }

$dist = Join-Path $repoRoot "apps/web/dist"
if (-not (Test-Path (Join-Path $dist "index.html"))) { throw "Build produced no index.html in $dist" }

# Hashed build output first, then everything else, then remove files no longer built.
Invoke-Native aws @("s3", "sync", (Join-Path $dist "assets"), "s3://$bucket/assets", "--delete",
    "--cache-control", "public,max-age=31536000,immutable")
Invoke-Native aws @("s3", "sync", $dist, "s3://$bucket", "--delete", "--exclude", "assets/*",
    "--cache-control", "no-cache")

# Both distributions serve this build.
foreach ($id in @($distribution, $portfolioDistribution)) {
    Invoke-Native aws @("cloudfront", "create-invalidation", "--distribution-id", $id, "--paths", "/*")
}
Write-Host "Frontend published. Site: $(Push-Location $platform; (terraform output -raw site_url).Trim(); Pop-Location)"
