# LiveFolio Preview Infrastructure

This Terraform configuration is owned by the preview workstream and has
separate state from Dokmak's platform stack. It owns a dedicated 10.50.0.0/16
VPC, two public /24 subnets, Internet Gateway and public routing. ECS explicitly
assigns public IPs; no NAT Gateway, private subnets or VPC peering are required.
It owns the preview ALB/security groups/CloudFront proposal plus
DynamoDB, SQS/DLQ, Lambda workers, ECR, CodeBuild, ECS/Fargate, EventBridge,
CloudWatch Logs, SSM runtime policy, and preview-specific IAM.

Do not apply it until the team approves the API/IAM and secret contracts, the
permanent per-project CloudFront lifecycle, the cost limit, and the Terraform plan.
See `docs/proposals/aws-preview-integration-revision.md`. The S3 backend uses
the approved bucket and `previews/dev/terraform.tfstate`, with S3 lockfiles.
Local verification must use `init -backend=false`; remote initialization and
deployment require approval. Never access the platform state key.

The API Gateway HTTP API uses stage `dev`, explicit AWS_IAM routes, and a
FastAPI/Mangum Lambda outside the VPC. `backend_invocation_policy` describes
permissions for the platform's single EC2 credential chain. Terraform does not
create or modify that platform role. Build the Linux/Python 3.12 package using
`apps/preview/build_lambda.ps1` and set `control_api_package_path` to its zip.

```sh
terraform init -backend=false
terraform fmt -check
terraform validate
terraform plan -var="aws_region=<approved-region>"
```

If provider initialization fails with a checksum 404, verify access to
`releases.hashicorp.com`; Terraform cannot validate provider-backed resources
until the official provider package and checksums are reachable.

The CodeBuild worker accepts only public HTTPS GitHub repositories. Runtime
values are supplied as CodeBuild environment overrides by the internal worker:
`REPOSITORY_URL`, `SOURCE_REVISION`, `DOCKERFILE_PATH`, and immutable
`IMAGE_TAG`. Secret values are never supplied to builds.

The SQS event source uses batch size one, partial-batch failure reporting, and
maximum concurrency two. A project build message is retried five times before
SQS moves it to the DLQ. CodeBuild itself is limited to two simultaneous builds.
The worker returns after starting CodeBuild; terminal results arrive through
EventBridge and update the DynamoDB job record.

The global runtime policy is created at
`/<project>/<environment>/previews/runtime-policy`. Terraform seeds the reviewed
defaults and then ignores value changes because the authorized admin API owns
subsequent edits.
# Platform CloudFront protection gate

Before an approved plan/apply, run the read-only checker from the repository root:

```powershell
.\.venv-preview\Scripts\python.exe apps/preview/verification/platform_inventory.py --output docs/reviews/platform-distribution-inventory-2026-11-15.json
```

Supply `--protected-arn <exact ARN>` for every platform/unowned distribution.
Pass the same list as `protected_platform_distribution_arns` to Terraform and
set `platform_distribution_inventory_confirmed=true` only after this check passes.
An empty list is valid only when the inventory contains no non-preview resources.
The lifecycle identity explicitly denies all CloudFront actions on listed ARNs,
even if ownership tags are missing or spoofed. DK must tag future platform
distributions `Workstream=Platform` at creation and coordinate their ARNs before
exposure to this identity. Unknown future untagged resources are not automatically
protected. The boolean is an operator attestation, not a live inventory lookup.
