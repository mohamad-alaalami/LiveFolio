param([string]$OutputDirectory = "$PSScriptRoot/.build/control-api")
$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath $OutputDirectory) {
    throw 'Choose a new empty output directory to avoid packaging stale files.'
}
New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null
python -m pip install --platform manylinux2014_x86_64 --implementation cp --python-version 3.12 --only-binary=:all: --target $OutputDirectory -r "$PSScriptRoot/requirements-lambda.lock"
if ($LASTEXITCODE -ne 0) { throw 'Lambda dependency packaging failed.' }
Copy-Item -LiteralPath "$PSScriptRoot/livefolio_preview" -Destination $OutputDirectory -Recurse
Copy-Item -LiteralPath "$PSScriptRoot/lambdas/coordination.py" -Destination $OutputDirectory
Compress-Archive -Path "$OutputDirectory/*" -DestinationPath "$OutputDirectory.zip"
Write-Output "Control API package: $OutputDirectory.zip"
