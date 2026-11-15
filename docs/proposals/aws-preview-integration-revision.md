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
| `project_preview_domain` | One permanent AWS-generated CloudFront domain per project; pending lifecycle implementation |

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

Historical proposal below. Current implemented contract and security details:
`docs/proposals/preview-runtime-api.md`. Current costs:
`docs/reviews/preview-cost-2026-11-15.md`. The two-VPC master brief supersedes
the older shared-network ownership and proposed-only sections in this document.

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

## Permanent per-project CloudFront plan

The reusable ten-domain pool is rejected. Each successfully deployed project
receives one standard CloudFront distribution and AWS-generated HTTPS domain.
That domain is permanently bound to the project and is never reassigned to an
unrelated project. The browser can retain project-local cookies, storage and
service workers without crossing into another project's origin.

### Account and ALB capacity

The account's applied quotas were read on 2026-11-14:

- 500 CloudFront web distributions per account, adjustable;
- 100 non-default rules per ALB, adjustable; and
- 100 target groups per ALB, not adjustable.

The account currently has zero CloudFront distributions and zero ALBs. A
permanent domain consumes distribution quota even while its container is
stopped, but it consumes no ALB rule or target group while stopped. Running
preview capacity therefore remains independently bounded by the runtime policy
and the 100-target-group ALB ceiling.

The provisioning service must stop accepting new live-project deployments at
450 distributions, emit an operational alarm at 400, and leave 50 entries of
headroom for deployment/replacement operations. A quota increase must be
requested before raising that application ceiling.

### Provisioning state machine

1. The first successful project build writes `DOMAIN_REQUIRED` idempotently.
2. A dedicated lifecycle Lambda creates one distribution using a deterministic
   caller reference derived from the project UUID. Concurrency is limited to
   two creations.
3. The distribution uses the preview ALB as its HTTP origin, caching disabled,
   all required methods forwarded, HTTPS viewer redirect, and a random
   256-bit `X-Livefolio-Route` origin header. The value is stored only in
   protected runtime state and the CloudFront configuration.
4. State becomes `PROVISIONING` with distribution ID/domain/ETag. A scheduled
   reconciler polls rather than holding a Lambda invocation open. AWS says
   propagation usually completes within minutes.
5. State becomes `READY` only when CloudFront reports `Deployed`. Launch is
   rejected with a retryable status until then.
6. When a task runs, its temporary ALB rule matches that project's route token
   and forwards to the task target group. On idle stop, the rule/target group
   are deleted; the permanent domain remains and receives the ALB default 404
   until the next launch.

### Retirement and deletion

Removing a project from a draft is not sufficient to delete its distribution,
because a published snapshot may still reference it. HH must send an explicit
retirement event only after no published slot references the project.

The lifecycle worker marks the domain `RETIREMENT_REQUESTED`, waits a seven-day recovery
window, disables the distribution using its current ETag, waits for `Deployed`,
then deletes it using the new ETag. AWS requires disable-and-propagate before
deletion, and a deleted distribution cannot be recovered. Failed cleanup is
retried and surfaced in admin operations. The domain is never reused.

### Security implications

- Permanent origins eliminate cross-project cookie, local-storage, IndexedDB,
  cache and service-worker reuse.
- The ALB accepts traffic only from the AWS CloudFront origin-facing prefix
  list; tasks accept traffic only from the ALB security group.
- A random origin-only route token prevents routing by a user-chosen project
  identifier. It is never a browser authentication credential.
- CloudFront forwards application cookies and authorization headers only to the
  bound project. Caching remains disabled to prevent user-specific responses
  from being shared.
- The frontend iframe still requires a restrictive sandbox and tests for CSP,
  `X-Frame-Options`, cookies, WebSockets and absolute asset paths. Permanent
  origins solve cross-project persistence but do not make arbitrary containers
  safe to embed.

CloudFront provisioning/deletion IAM is limited to the lifecycle Lambda. The
worker uses a stable caller reference and searches for the matching existing
distribution before every create retry, so a crash after AWS accepted a create
cannot allocate a second domain. It records only AWS error codes, never token
values or service error messages. Terraform owns the worker, schedule, quota
metric/alarm, and IAM; distributions are intentionally asynchronous resources.

AWS documents that an origin custom header overwrites a viewer-supplied header
of the same name before the request reaches the origin. Therefore a visitor
cannot select another project by supplying `X-Livefolio-Route`. The ALB also
accepts network traffic only from the CloudFront origin-facing managed prefix
list. The public domain status model excludes `routeToken`, and tests assert
that safe failures and API responses do not expose it.

## Cost estimate — us-east-1, November 2026

Assumptions: 730-hour month, two AZs, permanent per-project CloudFront domains, 0.25 vCPU/0.5 GB
Linux/x86 Fargate tasks, 10-minute average preview session, 20 builds/month at
five minutes each, ten project secrets, 5 GB of ECR images, 1 GB of logs, and
traffic below AWS always-free request/data allowances. Taxes are excluded.

| Service | Estimate | Calculation/notes |
| --- | ---: | --- |
| Preview ALB hourly charge | $16.43/month | `$0.0225 × 730`; LCU usage is additional |
| ALB public IPv4 | about $7.30/month | two AZ addresses × `$0.005/hour × 730` |
| CloudFront | $0 at assumed usage | Standard distributions have no fixed hourly fee; aggregate pay-as-you-go free tier includes 1 TB and 10M HTTP(S) requests monthly |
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

The one-minute domain lifecycle schedule adds about 43,800 short Lambda
invocations per month. At 256 MB and typical sub-second execution this remains
inside Lambda's monthly free request and compute allowances for the expected
course account; CloudWatch custom-metric/alarm charges can add roughly $0.40
per month after any applicable free tier. The updated planning range is
therefore **$26–$33/month**, still centered near **$29/month**.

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
- Dokmak/HH approve this permanent-domain lifecycle and the retirement event.
- Mohamad approves the Terraform state/OIDC workflow and apply plan.
- The team selects the monthly budget and notification recipients.
