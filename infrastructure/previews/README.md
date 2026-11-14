# LiveFolio Preview Infrastructure

This Terraform configuration is owned by the preview workstream and has
separate state from Dokmak's platform stack. It consumes the platform `vpc_id`
and `public_subnet_ids`; it does not create a VPC, subnet, Internet Gateway, or
route table. It owns the preview ALB/security groups/CloudFront proposal plus
DynamoDB, SQS/DLQ, Lambda workers, ECR, CodeBuild, ECS/Fargate, EventBridge,
CloudWatch Logs, SSM runtime policy, and preview-specific IAM.

Do not apply it until the team approves the API/IAM and secret contracts, the
permanent per-project CloudFront lifecycle, the cost limit, and the Terraform plan.
See `docs/proposals/aws-preview-integration-revision.md`. No backend block is
committed because the state key and GitHub OIDC workflow require Mohamad's
review.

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
