# LiveFolio infrastructure

> **Status: review required.** Nothing here has been applied to AWS except what the platform README lists as deployed.
> Read [ARCHITECTURE.md](../ARCHITECTURE.md) and [CONTRACTS.md](../CONTRACTS.md) first.

LiveFolio runs in the team's shared AWS account, in **us-east-1**. The infrastructure is split into two independent Terraform configurations with separate state, and two independent VPCs. Each has exactly one owner.

| Folder | Owner | VPC | Scope |
| --- | --- | --- | --- |
| `infrastructure/platform/` | Hasan Dokmak | Platform VPC `10.40.0.0/16` | Backend EC2 host, RDS PostgreSQL, Cognito, S3 and CloudFront for the application, platform IAM, secrets and monitoring |
| `infrastructure/previews/` | Hasan Hijazi | Preview VPC `10.50.0.0/16` | Preview ALB, ECS/Fargate, SQS, CodeBuild, preview ECR, preview CloudFront distributions, routing and runtime secrets |

## Ownership rules

1. **Separate state.** The platform stack stores state under `platform/<environment>/terraform.tfstate`. It never reads or writes preview state, and the preview stack never reads platform state.
2. **No connection between the VPCs.** No peering, Transit Gateway, VPN, shared subnet or route between `10.40.0.0/16` and `10.50.0.0/16`. The only integration is the backend calling the preview control API over HTTPS with IAM (SigV4). Platform code contains no `data` lookup, `import`, `moved` block or `terraform_remote_state` that refers to a preview resource.
3. **Tags mark the owner.** Every platform resource carries `Workstream = Platform`. Preview resources carry `Workstream = Previews`. The tag is compared case-insensitively.
4. **Names mark the owner.** Platform resources are named `livefolio-<environment>-platform-<component>`. Preview resources use `livefolio-<environment>-previews-<component>`, and the preview CodeBuild log group is `/livefolio/<environment>/preview-builds`.
5. **IAM enforces it.** Every IAM role the platform stack creates uses the permissions boundary in [platform/iam_boundaries.tf](platform/iam_boundaries.tf), which denies access to preview resources.
6. **Plans are checked.** [platform/tests/check_plan_ownership.py](platform/tests/check_plan_ownership.py) fails any platform plan that touches a preview resource, and [platform/tests/check_network_plan.py](platform/tests/check_network_plan.py) fails any plan that would connect the two VPCs.

Rules 3 and 4 follow what the preview stack already implements on the `HJ` branch: the `livefolio-<env>-previews` name prefix, `Workstream = "Previews"`, `ManagedBy = "Terraform"`, and the environment set `dev`, `staging`, `prod`.

## Decisions recorded for both stacks

Decided by the platform owner unless stated otherwise.

| Item | Decision |
| --- | --- |
| AWS account | The team's shared account. The platform stack refuses to run against any other account ID |
| Region | `us-east-1` for both stacks |
| Environments | `dev`, `staging`, `prod`. Only `dev` is intended until a second environment is needed |
| Networks | Two independent VPCs, decided 2026-11-14. Platform: `10.40.0.0/16`, two public and two isolated private subnets, no NAT. Preview: `10.50.0.0/16`, created and owned by the preview stack, no NAT. See [platform/docs/shared-outputs.md](platform/docs/shared-outputs.md) |
| Platform state | S3 bucket created by [platform/bootstrap/](platform/bootstrap/), key `platform/<environment>/terraform.tfstate`. Platform only |
| Preview state | Separate. The platform bucket grants preview identities no access. The preview stack needs its own bucket or a separate arrangement, with key `previews/<environment>/terraform.tfstate`. It has no backend block yet |
| Backend to preview API | HTTPS to the preview API with IAM/SigV4, using the backend's EC2 instance role. The permissions-boundary question is in [platform/docs/proposals/preview-api-invoke-exception.md](platform/docs/proposals/preview-api-invoke-exception.md) |

## Change control

- `terraform apply` is never run without explicit approval from the stack owner. Access to the AWS account is not permission to deploy.
- Terraform pull requests run `fmt`, `validate` and `plan`. Apply is a separate, manually approved step.
- Changes to IAM boundaries, or to anything the other stack depends on, need review from both owners and Mohamad.
- Real account IDs, state files, `terraform.tfvars` and `backend.hcl` are never committed.

See [platform/README.md](platform/README.md) for how to work with the platform stack.
