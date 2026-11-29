param([string]$Profile = 'livefolio-infra')
$ErrorActionPreference = 'Stop'
# Action-name validation only. This does not simulate effective IAM permissions.
$taskText = (Get-ChildItem $PSScriptRoot -Filter *.tf | Get-Content -Raw) -join "`n"
$taskActions = [regex]::Matches($taskText, '"((?:cloudfront|elasticloadbalancing|dynamodb|ecs|iam|sqs|ssm|secretsmanager|codebuild|ecr|logs|cloudwatch|lambda|execute-api|sts|states|events|s3|polly|bedrock):[A-Z][A-Za-z]+)"') |
    ForEach-Object { $_.Groups[1].Value } |
    Where-Object { $_ -notin @('iam:PassedToService', 'iam:PermissionsBoundary') } | Sort-Object -Unique
$taskPolicy = @{ Version='2012-10-17'; Statement=@(@{Effect='Allow';Action=@($taskActions);Resource='*'}) } | ConvertTo-Json -Depth 5 -Compress
$taskResult = aws accessanalyzer validate-policy --policy-document $taskPolicy --policy-type IDENTITY_POLICY --profile $Profile --region us-east-1 --output json
if ($LASTEXITCODE -ne 0) { throw 'AWS policy validation failed.' }
$taskErrors = @(($taskResult | ConvertFrom-Json).findings | Where-Object findingType -eq 'ERROR')
if ($taskErrors.Count) { $taskErrors | ConvertTo-Json -Depth 10; throw 'Invalid IAM action names.' }
Write-Output "Validated $($taskActions.Count) IAM action names with AWS Access Analyzer; no errors. Effective permissions still require integration testing."
