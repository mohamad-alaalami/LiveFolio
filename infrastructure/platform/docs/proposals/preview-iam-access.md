# Proposal: least-privilege AWS access for the preview workstream (Hasan Hijazi)

> **Status: proposal for review. Nothing has been created in IAM.** No user, role, policy or bucket-policy change exists. The policy documents in [preview-iam/](preview-iam/) use the placeholders `<ACCOUNT_ID>` and `<STATE_BUCKET>`.

## Why this is needed

Today the account has exactly one IAM user, `livefolio-infra`, with `AdministratorAccess`. Anyone using it can read and write **every** Terraform state, Cognito, RDS and billing. Sharing the state bucket between the two workstreams is only safe if the preview workstream has its **own identity that cannot reach platform resources**. That identity does not exist yet. Until it does, Hijazi should not initialise a backend in the shared bucket, and the admin login must not be given to him.

## Design

Three layers, each enforced by AWS and none depending on anyone following a convention.

| Layer | What it is | What it guarantees |
| --- | --- | --- |
| **Identity** | IAM user `livefolio-hijazi`: console sign-in and `aws login` only, MFA required, no AWS permissions of its own except assuming the deployer role | No long-lived access keys. Nothing can be done without MFA |
| **Deployer role** | `/livefolio/access/livefolio-dev-previews-deployer`, 4-hour sessions. Six policies, below | He can create and change **only preview-owned resources**, and only resources tagged `Workstream=Previews` |
| **Boundary** | `livefolio-dev-previews-permissions-boundary`, mandatory on every IAM role he creates | A role he creates (Lambda, ECS, CodeBuild) can never exceed an allow-list of preview actions, whatever policy he attaches to it |

All platform-owned IAM objects live under the path `/livefolio/access/`. The deployer is explicitly denied any change under that path, so he cannot edit his own role, the boundary, or the guardrails. The policies, the user and the role would be created by the **platform stack** (a future `access.tf`), reviewed as a Terraform plan like everything else, and applied only with approval. IAM objects cost nothing.

### The six deployer policies and the boundary

| File | Purpose |
| --- | --- |
| [01-deployer-state.json](preview-iam/01-deployer-state.json) | Read and write `previews/*/terraform.tfstate`; create, read and delete only its own `.tflock` files; **explicit deny on everything under `platform/`** |
| [02-deployer-services-a.json](preview-iam/02-deployer-services-a.json) | DynamoDB, SQS, ECR, CodeBuild, CloudWatch Logs, EventBridge rules, SSM parameters and alarms, each scoped to the names `livefolio-*-previews-*` (or `/livefolio/*/previews/*`) |
| [03-deployer-services-b.json](preview-iam/03-deployer-services-b.json) | Lambda, ECS clusters, the HTTP API and the load balancer, scoped by name or by the `Workstream=Previews` tag |
| [04-deployer-network.json](preview-iam/04-deployer-network.json) | His own VPC, subnets, Internet Gateway, route tables and security groups. Creation requires the tag `Workstream=Previews`; changes and deletes require the tag on the object |
| [05-deployer-iam-guard.json](preview-iam/05-deployer-iam-guard.json) | May create only roles named `livefolio-*-previews-*` **and only with the preview boundary attached**; may attach only preview-named policies; may pass roles only to Lambda, ECS, CodeBuild and EventBridge; cannot remove or swap a boundary or edit the boundary policy |
| [06-deployer-guardrails.json](preview-iam/06-deployer-guardrails.json) | **Explicit denies that beat every allow:** anything tagged `Workstream=Platform`; platform-named buckets, roles, policies, parameters, secrets and log groups; Cognito, RDS, billing, budgets and Organizations; creating users, keys and groups; trust-policy edits; stopping CloudTrail; any region but `us-east-1` |
| [07-preview-permissions-boundary.json](preview-iam/07-preview-permissions-boundary.json) | The ceiling for roles he creates: exactly the runtime actions in his Terraform (state table, queues, builds, images, Fargate, load-balancer rules, project secrets, parameters, logs), plus the same platform denies. CloudFront access only for distributions tagged `Workstream=Previews` |
| [08-user-inline-assume-role.json](preview-iam/08-user-inline-assume-role.json), [09-deployer-role-trust.json](preview-iam/09-deployer-role-trust.json) | The user may assume only the deployer role, and only with MFA. The role trusts only that user, only with MFA |

The AWS managed policies `SignInLocalDevelopmentAccess` and `IAMUserChangePassword` are also attached to the user, as for `livefolio-infra`.

## State isolation (both directions)

| | `platform/dev/...` (ours) | `previews/dev/...` (his) |
| --- | --- | --- |
| Platform identity | read and write (today `livefolio-infra`; the narrow policy B is proposed for later) | no access once the optional bucket policy below is in place |
| Preview deployer | **explicit deny** | read and write the state, manage its own lock file |
| Roles either side creates | the platform boundary denies `previews/*` objects | the preview boundary grants no S3 at all |

- **Listing:** he needs `s3:ListBucket` on the whole bucket, so he can see the names of our keys but not their contents. Restricting listing by prefix would make Terraform treat a missing state as an access error.
- **Locking:** `use_lockfile = true`. The two stacks use different lock objects, so they never block each other.
- **Optional second layer:** a bucket-policy statement denying `previews/*` to everyone except the deployer role and the admin user, and `platform/*` to the deployer. It would be applied through the bootstrap configuration. It adds protection against a future wrongly attached policy, but the real boundary is the identity separation above. The account's root user can always repair a bucket policy.
- **Admin identity:** `livefolio-infra` remains able to read both states. That is accepted, because it is the platform owner's break-glass identity and our own plans never touch `previews/`. It must never be shared.

## Evidence

- **AWS policy validator** (`accessanalyzer validate-policy`): **0 errors** on all nine documents. It found two real problems during drafting, both fixed: a `StringLike` on an ARN key, and an action that does not exist (below).
- **66 simulated scenarios** with `iam simulate-custom-policy` (read-only, attaches nothing), all as designed. A sample:

| Attempt | Result |
| --- | --- |
| Read or write `platform/dev/terraform.tfstate` | explicit deny |
| Create a role without the boundary, with another boundary, or named `livefolio-dev-platform-*` | denied |
| Attach `AdministratorAccess` to a preview role | denied |
| Change his own deployer role or edit the boundary | explicit deny |
| Delete or alter the platform VPC or a platform security group (tagged `Platform`) | explicit deny |
| Create a VPC with no `Workstream` tag, or in another region | denied |
| Cognito, RDS, billing, platform S3 or secrets | explicit deny |
| A role with a wildcard policy plus the boundary: touch a platform secret, the platform network, or a distribution tagged `Platform` | denied |
| The same role: write its state table, run a Fargate task, create a CloudFront distribution tagged `Previews` | allowed |

The simulator evaluates policy logic with the context I supply. It does **not** prove how AWS populates tags on every service call.

## What must change in his code first

1. **Invalid IAM action.** `infrastructure/previews/workers.tf:414` grants `cloudfront:CreateDistributionWithTags`. That action **does not exist** (AWS's validator rejects it). The API call is authorized by `cloudfront:CreateDistribution` plus `cloudfront:TagResource`. As written, his domain Lambda is denied the first time it creates a distribution. His unit tests mock AWS, so they cannot catch this. It is the only invalid action among the 44 in his Terraform.
2. **Distribution tag.** `apps/preview/lambdas/domain_lifecycle.py` tags distributions with `Project`, `ManagedBy`, `ProjectId` and `PortfolioId` but not **`Workstream=Previews`**. Tag-scoped permissions (his own and the boundary's) need it, and it is what stops his role from ever modifying our future frontend distribution.
3. **Boundary on every role.** His eight `aws_iam_role` resources need `permissions_boundary` set to the preview boundary, or the deployer cannot create them.
4. **Tags on create.** His provider default tags already add `Workstream=Previews`; the deployer requires it on VPC, subnet, gateway, route table, security group, load balancer and API.
5. **Terraform version and backend.** Official Terraform 1.11 or newer with `use_lockfile`, and a backend block pointing at `previews/dev/terraform.tfstate`. His documents still cite OpenTofu.

## Known limits and residual risks

- **Permission discovery.** The policies come from his committed Terraform (21 resource types). His VPC, HTTP API and Secrets Manager code are not pushed, so those parts are derived from his description. Expect a few missing read actions on the first plan. The process: he runs `plan`, I review each `AccessDenied`, and nothing is widened without approval.
- **API Gateway tag semantics.** Whether a tag on the HTTP API governs its routes, stages and integrations is the part I'm least sure of. The fallback is to scope those actions to the API ID after it exists.
- **The deployer can run code.** He can create Lambda functions, but only with roles bounded by the preview boundary, which has no S3, IAM, Cognito, RDS or platform-secret access.
- **Metadata visibility.** `ec2:Describe*` and similar reads cannot be scoped. He can see that our VPC and subnets exist, not change them.
- **Trust policies** cannot be edited after creation (explicitly denied); changing one means replacing the role.
- **Cost.** IAM is free. The boundary does not cap spending, so an AWS Budget is still needed.

## Steps once approved (none done)

1. Add `access.tf` to the platform stack: the policies, the boundary, the deployer role and the user. Show the plan; apply separately.
2. Set the user's console password and enrol MFA.
3. He signs in with `aws login`, assumes the deployer role, and runs `terraform plan` for his stack.
4. Review and approve any missing read actions the plan reveals.
5. Optionally apply the bucket-policy second layer.
6. Only then does he initialise the shared state key.

## Decisions requested

1. Create the separate identity and the policy set above.
2. Confirm the user name and the person who sets up its password and MFA.
3. Choose whether to add the bucket-policy second layer.
4. Ask Hijazi for the five code changes above.
