# AWS preview integration revision

> Status: review required; no Terraform apply. Revised after Dokmak's ownership
> review on 2026-11-14.

## Ownership and Terraform boundary

Dokmak's platform stack owns the VPC, public/private subnets, Internet Gateway,
route tables, and all main-platform networking. Hijazi's preview stack does not
create or import those resources.

Dokmak provides these Terraform outputs:

| Output | Type | Requirement |
| --- | --- | --- |
| `vpc_id` | string | VPC based on the reviewed `10.40.0.0/16` layout |
| `public_subnet_ids` | list(string) | At least two public subnets in distinct availability zones with Internet Gateway routes and automatic public-IP assignment supported |
| `private_subnet_ids` | list(string) | Informational for future private integrations; not consumed by the preview stack today |

Hijazi's preview stack consumes `vpc_id` and `public_subnet_ids` as explicit
variables. It owns the preview ALB, ALB and task security groups, listener,
runtime target groups/rules, CloudFront preview delivery, ECS/Fargate, ECR,
CodeBuild, SQS/DLQ, DynamoDB, Lambda workers, EventBridge rules, preview logs,
and SSM runtime policy.

Hijazi provides these reviewed integration outputs:

| Output | Consumer |
| --- | --- |
| `preview_api_endpoint` | HH's FastAPI backend; pending API hosting implementation |
| `preview_api_invoke_role_arn` | Dokmak/HH backend role configuration; pending auth implementation |
| `preview_api_admin_invoke_role_arn` | HH admin-only adapter; pending auth implementation |
| `runtime_policy_parameter_name` | Authorized admin integration |
| `preview_state_table_name` | Operations only; HH must use the HTTP API rather than direct table access |
| `preview_ecr_repository_url` | Operations/CI visibility |
| `ecs_cluster_arn` | Admin operations/monitoring integration |
| `preview_task_log_group_name` | Authorized log-query integration |
| `preview_slots` | Internal preview routing; never promoted as portfolio URLs |

## Preview control API and IAM contract

Proposed hosting is API Gateway HTTP API with `AWS_IAM` route authorization in
front of the preview FastAPI adapter. Browser clients never call this API and
never receive AWS credentials. HH's FastAPI backend verifies the Cognito user,
ownership, publication status, and admin role before signing a service request.

The normal backend invocation policy is limited to:

- `POST /v1/deployments`
- `GET /v1/deployments/{jobId}`
- `POST /v1/portfolio-visits`
- `PUT /v1/visitor-sessions/heartbeat`
- `DELETE /v1/portfolios/{portfolioId}/visitor-sessions/{sessionId}`
- `POST /v1/previews/start`
- `GET /v1/previews/{projectId}`

The separate admin invocation policy is limited to:

- `GET /v1/runtime-policy`
- `PUT /v1/runtime-policy`
- `POST /v1/previews/stop`

Both policies use `execute-api:Invoke` against exact stage/method/path ARNs, not
`*`. The preview service rejects unsigned calls. Request bodies continue to use
the Pydantic contract in `apps/preview/livefolio_preview/models.py`. Idempotency
uses `requestId`; canonical portfolio/project IDs are the PostgreSQL UUIDs
owned by HH. API Gateway hosting, the role trust policies, and SigV4 integration
tests remain implementation work and require HH + Dokmak approval.

## Project secrets contract

One Secrets Manager JSON secret is proposed per project:

`/livefolio/<environment>/previews/projects/<projectId>/runtime`

The JSON object maps approved environment-variable names to values. Plaintext
values are accepted only by HH's authenticated backend and sent to an
authenticated secrets endpoint; they are never returned after saving, placed
in deployment messages, sent to CodeBuild, exposed to browsers, or written to
logs. Deployment records store only secret names and an approved version ID.

At launch, ECS injects the pinned secret version through container `secrets`.
The application task role has no `secretsmanager:GetSecretValue` permission.
The ECS execution role is limited to the project-secret ARN namespace. Exact
per-project execution-role creation and version pinning are not implemented yet
and remain an apply blocker.

## Reusable CloudFront pool review gate

The current proposal pre-creates ten AWS-generated CloudFront domains and
routes each one to the preview ALB with an origin-only slot header. Network and
container routing are isolated, but reassigning a domain to another project can
leave browser cookies, local storage, IndexedDB, cache, or a service worker from
the previous project. Therefore the pool is **not approved for apply yet**.

The team must validate one of these before deployment:

1. a reliable browser-origin reset that also removes hostile service workers;
2. iframe sandboxing strict enough to prevent persistent origin state while
   still supporting the agreed demo applications; or
3. permanent per-project CloudFront origins instead of reusable domains.

Until that validation is recorded with tests, Terraform plan is permitted but
Terraform apply is blocked.

## Cost estimate — us-east-1, November 2026

Assumptions: 730-hour month, two AZs, 10 CloudFront slots, 0.25 vCPU/0.5 GB
Linux/x86 Fargate tasks, 10-minute average preview session, 20 builds/month at
five minutes each, ten project secrets, 5 GB of ECR images, 1 GB of logs, and
traffic below AWS always-free request/data allowances. Taxes are excluded.

| Service | Estimate | Calculation/notes |
| --- | ---: | --- |
| Preview ALB hourly charge | $16.43/month | `$0.0225 × 730`; LCU usage is additional |
| ALB public IPv4 | about $7.30/month | two AZ addresses × `$0.005/hour × 730` |
| CloudFront | $0 at assumed usage | AWS pay-as-you-go free tier includes 1 TB and 10M HTTP(S) requests monthly; distributions have no fixed hourly fee |
| CodeBuild | $0 at assumed usage | 100 general1.small minutes/month are free; then `$0.005/minute` |
| Fargate compute | about $0.0021 per 10-minute task | 0.25 vCPU + 0.5 GB at current Linux/x86 rates |
| Fargate public IPv4 | about $0.00083 per 10-minute task | `$0.005/hour`; total task cost about `$0.0029` per 10 minutes |
| Secrets Manager | $4.00/month | ten project secrets × `$0.40`; `$0.05/10,000` API calls additional |
| ECR | about $0.50/month | 5 GB private storage × `$0.10/GB-month`; same-region Fargate transfer is free |
| CloudWatch Logs | about $0.50/month | 1 GB ingested × `$0.50/GB`; storage/query may add cost |
| DynamoDB | under $0.10/month | on-demand low-volume state; `$0.625/M` writes and `$0.125/M` reads in the official example |
| SQS, Lambda, EventBridge, SSM | approximately $0 | expected course traffic falls within published free allowances; no NAT Gateway or VPC endpoints are proposed |
| API Gateway | approximately $0 | expected below the new-account 1M-call monthly free allowance; usage pricing applies afterward |

Expected low-usage total: **approximately $29/month**, with a reasonable range
of **$26–$32/month** depending on ALB LCU, logs, image size, and task activity.
One continuously running 0.25-vCPU/0.5-GB preview with a public IPv4 is about
`$12.66/month`; five continuously running previews are about `$63.30/month` in
addition to the baseline. Idle shutdown is therefore a required cost control.

Recommended initial AWS Budget: `$50/month`, with notifications at 50%, 80%,
and 100%. This recommendation is not authorization to create the budget.

Official pricing references:

- https://aws.amazon.com/elasticloadbalancing/pricing/
- https://aws.amazon.com/vpc/pricing/
- https://aws.amazon.com/fargate/pricing/
- https://aws.amazon.com/codebuild/pricing/
- https://aws.amazon.com/cloudfront/pricing/
- https://aws.amazon.com/secrets-manager/pricing/
- https://aws.amazon.com/ecr/pricing/
- https://aws.amazon.com/dynamodb/pricing/
- https://aws.amazon.com/lambda/pricing/
- https://aws.amazon.com/api-gateway/pricing/
- https://aws.amazon.com/cloudwatch/pricing/

## Approval checklist before apply

- Dokmak confirms the exact `vpc_id` and two `public_subnet_ids` outputs.
- HH and Dokmak approve the API Gateway route/IAM contract.
- HH and Hijazi approve the project-secret request/version contract.
- The team approves and tests one CloudFront browser-origin isolation option.
- Mohamad approves the Terraform state/OIDC workflow and apply plan.
- The team selects the monthly budget and notification recipients.
