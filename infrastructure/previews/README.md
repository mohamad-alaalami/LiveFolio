# LiveFolio Preview Infrastructure

This Terraform configuration is owned by the preview workstream and has
separate state from `infrastructure/platform/`. It currently defines the
reviewable build foundation: DynamoDB state, SQS/DLQ, a Lambda queue worker,
ECR, CodeBuild, an EventBridge build-result Lambda, CloudWatch Logs, SSM runtime policy, and
least-privilege IAM.

Do not apply it until the team reviews the region, limits, IAM boundary, costs,
and Terraform plan. No backend block is committed because the state bucket and
state key require reviewed platform coordination.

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
