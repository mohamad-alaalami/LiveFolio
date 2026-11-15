# Platform stack

> **Status: review required. Nothing here has been applied to AWS.** Owner: Hasan Dokmak. Issue: I01 (#42).

This is the Terraform foundation for the main LiveFolio platform. It contains no VPC, RDS, Cognito or other platform resources yet. Those are added step by step as the application team completes the features that need them.

## What is here

| Path | Purpose |
| --- | --- |
| `bootstrap/` | One-time configuration that creates the S3 bucket for platform Terraform state |
| `versions.tf`, `providers.tf`, `backend.tf` | Terraform and provider versions, the us-east-1 provider locked to the shared account, the S3 backend |
| `variables.tf`, `locals.tf` | Inputs, naming prefix and standard tags |
| `iam_boundaries.tf` | Permissions boundary for every IAM role this stack creates |
| `cognito.tf` | Cognito user pool, managed login domain, public app client and admin group (I08) |
| `network.tf` | Platform VPC `10.40.0.0/16`, public and isolated private subnets, Internet Gateway, routes and the backend and database security groups (I02) |
| `outputs.tf` | Stack outputs |
| `docs/shared-outputs.md` | The two-VPC architecture, this stack's outputs, and how the backend reaches the preview system |
| `docs/proposals/` | Proposals awaiting approval, for example [the permissions-boundary question for the preview API](docs/proposals/preview-api-invoke-exception.md) |
| `tests/` | Checks run on a plan, each with its own tests: nothing touches preview resources, Cognito matches the application code, the network matches the agreed design and is not connected to the preview VPC, and `.env.example` matches the code |

## Requirements

- Terraform 1.11 or newer. The pin is in `versions.tf`.
- AWS credentials for the shared account, supplied through your own AWS profile. No keys go in this repository.
- Python 3.12 or newer for the tests.

## Working locally

Checks that need no AWS access:

```sh
terraform -chdir=infrastructure/platform fmt -check -recursive
terraform -chdir=infrastructure/platform init -backend=false
terraform -chdir=infrastructure/platform validate
python -m unittest discover -s infrastructure/platform/tests -v
```

Planning against AWS, once the state bucket exists:

```sh
cd infrastructure/platform
cp backend.hcl.example backend.hcl              # fill in bucket and environment
cp terraform.tfvars.example terraform.tfvars    # fill in account ID and environment
terraform init -backend-config=backend.hcl
terraform plan -out=tfplan
terraform show -json tfplan > plan.json
python tests/check_plan_ownership.py plan.json
python tests/check_cognito_plan.py plan.json
python tests/check_network_plan.py plan.json
```

`backend.hcl`, `terraform.tfvars`, `tfplan` and `plan.json` are ignored by git.

**Do not run `terraform apply` without explicit approval from Hasan Dokmak.**

## Bootstrap (one time, needs approval)

`bootstrap/` creates the state bucket. It keeps its own state in a local file because the bucket does not exist yet.

```sh
cd infrastructure/platform/bootstrap
cp terraform.tfvars.example terraform.tfvars    # fill in account ID
terraform init
terraform plan
```

Applying it is a separate, approved step. Afterwards, keep `bootstrap/terraform.tfstate` in a safe place outside git. The bucket has `prevent_destroy` set, versioning on, encryption on, public access blocked and non-TLS requests denied.

The bucket holds platform state only. Whether the preview stack shares it or uses its own bucket is still open, and nothing here grants preview identities access.

## Conventions

- Region: `us-east-1`, enforced by variable validation.
- Account: the provider refuses to run against any account other than `aws_account_id`.
- Names: `livefolio-<environment>-platform-<component>`, built from `local.name_prefix`.
- Tags: `Project`, `Environment`, `Workstream` (`Platform`), `Stack`, `Owner`, `ManagedBy` (`Terraform`), applied through provider default tags.
- Environments: `dev`, `staging` or `prod`, matching the preview stack.
- Networks: this stack owns the platform VPC only. The preview stack owns a separate VPC. Nothing connects them.

## Validation status

- Checked with Terraform 1.17.1 and AWS provider 6.73: `fmt -check`, `validate`, and a `plan` against the real S3-backed state. All Python tests pass.
- **Deployed and verified against real AWS:** the state bucket, the IAM permissions-boundary policy, and the Cognito user pool, client, domain and group.
- **Planned only (not applied):** the platform network in `network.tf`.
- **Registry access:** `terraform init` downloads providers from `registry.terraform.io`, which HashiCorp has at times answered with a regional "Content not available" page (header `x-amzn-waf-reason: geo`) from the development machine. Providers already downloaded are cached, so plan and apply of this stack keep working. Adding a new provider needs registry access, for example from a GitHub Actions runner.
- IAM: every role created here must set `permissions_boundary = aws_iam_policy.platform_boundary.arn`.
