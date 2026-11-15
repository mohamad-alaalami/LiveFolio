# Preview readiness review — 2026-11-15

Implementation is local on HJ, based on 433603b. Latest main inspected/tested:
d779f10. PR #98 is still draft and still points to 433603b. No commit, push,
PR mutation, AWS deployment, IAM change, budget change, or platform-state access
was performed. Existing platform infrastructure was not imported or modified.

Latest IAM review: `docs/reviews/iam-isolation-review-2026-11-15.md`.
Full simulation is 139/139 after inventory-based CloudFront protection and removal
of account-wide task-definition reads. Platform
distribution ARNs and ownership tags must stay coordinated; live acceptance
remains pending approved deployment. See the IAM review for this limitation.

## Delivered implementation

- Dedicated 10.50.0.0/16 preview VPC, two /24 public subnets, Internet Gateway,
  public routing and outputs; no NAT, private subnets, peering or platform inputs.
- Preview S3 backend, approved bucket, key previews/dev/terraform.tfstate, S3
  lockfile support. Preview prefix was empty before and after read-only planning.
- API Gateway HTTP API, dev stage, fifteen explicit AWS_IAM routes, FastAPI
  Lambda outside the VPC, invocation permissions and integration outputs.
- Full pinned Linux/Python 3.12 package builder and verified Linux import.
- Project ownership binding, write-only secret API, idempotent version IDs,
  deployment-time secret pinning, exact project execution policies and a runtime
  execution-role permissions boundary. Application tasks have no taskRoleArn.
  This boundary does not change the shared livefolio-infra deployment identity.
- Secret-only configuration redeploy reuses the image, pins a new version, and
  stops only the superseded task. Replays do not repin or stop newer tasks.
- Rollback versions have Secrets Manager retention labels. A signed retention
  endpoint releases only unused LiveFolio pins while protecting backend-declared
  published versions plus active/running versions. It never drops retained
  versions silently to bypass AWS's twenty-label limit.
- Explicit published-deployment selection, historical image/secret resolution,
  and visitor-session version bindings. Missing public bindings fail closed.
- Pinned trusted nginx proxy strips routing headers before untrusted application
  code. Both containers drop ALL capabilities and do not share PID/filesystems.
  The ALB can reach only the two possible proxy ports through the task SG.
- Correct CloudFront IAM action names, ownership tags, mutation tag conditions,
  preview listener scope and target-group prefix/tag scopes for ELB operations.
- Distributed lease serializes API mutations and workers, with a 120-second
  lease greater than each Lambda timeout. Busy operations return retryable
  conflicts. This intentionally favors correctness over high request throughput.
- Recovery across interrupted ECS starts, rule attachment, missing task events,
  expired CodeBuild idempotency tokens, and stale events. Definitions are reused
  across unchanged restarts. Revision metadata is retained because deregistration
  cannot be IAM-scoped safely; route records are marked cleaned after deletion.
- Idempotent seven-day retirement, no deadline reset, valid redeploy recovery,
  propagation-aware deletion, task shutdown, secret deletion recovery window and
  execution-role cleanup. Deleted project IDs remain tombstones.
- Bounded domain reconciliation (20 records/run with rotating cursor), at most
  two creations, warning at 400 and stop at 450 account distributions.
- Fixed missing job timestamp, request fingerprint checks and queue retry;
  tagged ECR images are retained so a global five-image rule cannot delete an
  active project's image. Git fetch option injection and Dockerfile symlink
  escape checks were hardened.

## Verification evidence

| Check | Result |
| --- | --- |
| Preview suite including real local Docker proxy, contract and inventory tests | 63 passed |
| Latest-main backend with local PostgreSQL 17 | 45 passed, no skips |
| HJ JavaScript tests | 23 passed |
| HJ web and runtime-contract production builds | Passed |
| Linux Python 3.12 Lambda package import | Passed |
| Official Terraform 1.13.5 formatting check | Passed |
| Official Terraform 1.13.5 provider-backed validation and plan | Passed after VPN enabled; HashiCorp-signed AWS 6.73.0 and Archive 2.8.1 |
| OpenTofu formatting/schema validation | Passed |
| AWS Access Analyzer action-name checks | 65 IAM action names; zero errors |
| Complete IAM policy validation | 12 documents; zero errors/warnings |
| AWS IAM positive/negative simulations | 139/139 passed with protected platform ARN inventory |
| Read-only CloudFront quota check | Applied quota 500 |
| Read-only preview-state-prefix check | Empty; no state/lock object created |

The real local proxy test confirms that normal authorization headers survive,
origin routing credentials do not reach an echo application, duplicate/case-
varied routing headers are removed, and the application cannot open a raw
packet-capture socket. These are local guarantees, not AWS network smoke tests.

The latest-main snapshot was tested in a temporary directory with a dedicated
local PostgreSQL container; application-owned files and the working branch were
not overwritten. Temporary test containers were removed after verification.

## Resource plan

Official Terraform 1.13.5 read-only plan against account 750544086628,
us-east-1, approved S3 preview key, correct preview-owned inputs and lock=false
(normal refresh enabled). This supersedes the earlier OpenTofu plan:

**89 to add, 0 to change, 0 to destroy.**

Inventory: 1 VPC, 2 subnets, IGW, route table/route/2 associations, 2 security
groups, ALB/listener, ECS cluster, ECR repository/lifecycle, CodeBuild project,
DynamoDB table, 2 SQS queues/redrive policy, SSM parameter, 6 Lambda functions,
SQS mapping, 4 EventBridge rules/targets, 5 Lambda permissions, 8 log groups,
capacity alarm, 9 IAM roles/9 inline policies/2 managed policies/1 attachment,
HTTP API/integration/stage and 15 routes. No platform resource is changed.

Per-project distributions, secret versions and execution roles are dynamic
runtime resources, so they are not individually counted in the Terraform plan.
No preview AWS resource was deployed or smoke-tested.

Local review artifacts (not portable deployment inputs):

- C:/Users/User/AppData/Local/Temp/livefolio-official-preview-iam-review.tfplan
- C:/Users/User/AppData/Local/Temp/livefolio-control-iam-reviewed-20261115.zip

Package SHA256: FEBEF0278724D072552065C06E5271AEB9ABC3A4474D56D4C040080B2D647DC2.

The provider-download blocker was resolved after the user enabled the VPN.
Official Terraform 1.13.5 for Windows was downloaded and its SHA256 verified
against HashiCorp's release checksums. Both providers installed with verified
HashiCorp signatures. Official init, fmt -check, validate and plan now pass.
The generated .terraform.lock.hcl records official selections/checksums and is
retained locally for review. Terraform's older backend SDK could not consume
the newer aws-login profile directly, so AWS CLI exported the active temporary
session into the verification process environment only; no credentials were
printed or written to source files. A separate local TF_DATA_DIR avoided reuse
of OpenTofu metadata. No apply was executed, and the preview state prefix was
confirmed empty afterward. Platform state was not read or modified.

Access Analyzer now also validates complete Terraform-derived policy documents.
AWS custom simulations check resource/condition/boundary decisions with synthetic
ARNs. They do not replace deployed cross-project/platform IAM acceptance tests.

## Integration and remaining external dependencies

The stable API/request/error/authentication specification is
docs/proposals/preview-runtime-api.md, with exact machine-readable schemas in
docs/contracts/preview-runtime.openapi.json. Terraform exports preview_api_endpoint,
preview_api_id, preview_api_stage and backend_invocation_policy. The single EC2
backend credential chain gets the invocation policy, including admin routes;
the application must enforce Cognito owner/admin permissions before signing.

Haidar/Malek must implement secret submission, store secret names/version
receipts without plaintext return values, and select the configuration-only
redeploy route when appropriate. Public visits and launches must supply the
published deployment job IDs rather than the latest draft build. They must
explicitly confirm the no-published-references retirement eligibility check.
After publication/rollback reference changes, they must submit the protected
secret-version set through the retention endpoint to release obsolete pins.
The existing main SigV4 client is already suitable; its public visit/launch
payloads need the new version bindings before AWS integration can succeed.

DK supplies the actual backend EC2 role ARN when created and attaches reviewed
invocation permissions. No platform VPC/subnet/RDS access is required.

Mohamad owns shared CI/OIDC/environment approvals. No workflow, deployment user,
permissions boundary on livefolio-infra, or platform state was changed. Review
and authorize commit/push/PR updates separately, then reconcile HJ with main and
run required CI. Issues #54/#61/#62/#63/#64/#66/#71/#78/#80 were read; AWS proof
issues remain open because deployment has not been authorized.

## Costs and residual risks

Current model: docs/reviews/preview-cost-2026-11-15.md. Light-use baseline roughly
$32-$42/month plus task-hours and traffic, with an explicit Container Insights
reserve. Each 0.25-vCPU/0.5-GB task plus IPv4 costs about $0.01734/hour. Monitoring,
retained images, secrets, traffic and shared free-tier eligibility affect actual
charges. The second VPC has no fixed charge. The earlier $26-$33 estimate was
too optimistic about monitoring; the combined $69 figure is not a spending cap.

Residual limits to review before deployment:

- CloudFront-to-ALB is HTTP under the approved domainless design. Viewer HTTPS
  does not encrypt this origin leg; the header is protected from application
  reflection but is not a replacement for transport security.
- CloudFront tag-on-create permissions require broad creation scope. Existing
  tagged non-preview resources are excluded by conditions; do not treat this as
  protection against every possible untagged-resource/tag-administration attack.
  The controller is trusted and applications have no AWS role credentials.
- The shared deployment identity is still administrator-capable. State keys and
  workstream rules are operational boundaries, not enforced account isolation.
- Untrusted application code receives its own secret values and has outbound
  internet access. It can leak those values, consume resources, or attack public
  endpoints. Platform endpoints still need authentication and rate limiting.
- CodeBuild executes untrusted Dockerfiles in isolated AWS build environments
  with a narrowly scoped ECR/log role; this is not a proof against container or
  builder vulnerabilities. No project runtime secrets are provided to builds.
- Global leases and DynamoDB scans impose a throughput ceiling. ALB target-group
  quota remains a hard AWS ceiling even though per-portfolio M is soft.
- Fargate capability/metadata behavior, real IAM isolation, CloudFront header
  behavior, WebSockets/cookies/iframe policies, retirement propagation and IAM
  execution-role propagation still require approved AWS acceptance tests.

## Actions requiring approval

Commit/push/update PR #98; any CI/OIDC/IAM changes; any Terraform apply/destroy;
runtime resource creation and billable smoke tests; backend role-policy
attachment; changes to billing/budgets. Official read-only validation/planning
has passed; CI and deployed security/integration acceptance remain required.
Platform state must never be migrated or accessed by this stack.

This is a local implementation and review handoff, not a claim that the complete
deployed system has passed security acceptance or is approved to launch.

## Local files changed

- apps/preview/verification/simulate_iam.py
- infrastructure/previews/export_iam_simulation_policies.ps1
- infrastructure/previews/tests/iam_render.tftest.hcl
- docs/reviews/iam-simulation-policies.json
- docs/reviews/iam-isolation-results-2026-11-15.json
- docs/reviews/iam-isolation-review-2026-11-15.md
- infrastructure/previews/.terraform.lock.hcl
- docs/contracts/preview-runtime.openapi.json
+- apps/preview/Dockerfile
- apps/preview/lambdas/build_result.py
- apps/preview/lambdas/deployment_worker.py
- apps/preview/lambdas/domain_lifecycle.py
- apps/preview/lambdas/ecs_task_state.py
- apps/preview/lambdas/runtime_reconciler.py
- apps/preview/livefolio_preview/api.py
- apps/preview/livefolio_preview/ecs_runtime.py
- apps/preview/livefolio_preview/factory.py
- apps/preview/livefolio_preview/models.py
- apps/preview/livefolio_preview/service.py
- apps/preview/requirements.txt
- apps/preview/tests/test_build_result.py
- apps/preview/tests/test_domain_lifecycle.py
- apps/preview/tests/test_ecs_runtime.py
- apps/preview/tests/test_ecs_task_state.py
- apps/preview/tests/test_runtime_policy.py
- apps/preview/tests/test_runtime_reconciler.py
- docs/proposals/aws-preview-integration-revision.md
- docs/proposals/preview-runtime-api.md
- infrastructure/previews/README.md
- infrastructure/previews/buildspec.yml
- infrastructure/previews/ecs.tf
- infrastructure/previews/edge.tf
- infrastructure/previews/outputs.tf
- infrastructure/previews/registry.tf
- infrastructure/previews/terraform.tfvars.example
- infrastructure/previews/variables.tf
- infrastructure/previews/workers.tf
- apps/preview/build_lambda.ps1
- apps/preview/lambdas/coordination.py
- apps/preview/livefolio_preview/lambda_handler.py
- apps/preview/livefolio_preview/project_secrets.py
- apps/preview/livefolio_preview/routing_proxy.py
- apps/preview/requirements-lambda.lock
- apps/preview/tests/conftest.py
- apps/preview/tests/test_contract.py
- apps/preview/tests/test_lambda_handler.py
- apps/preview/tests/test_proxy_docker.py
- apps/preview/tests/test_recovery.py
- apps/preview/tests/test_security.py
- docs/reviews/preview-cost-2026-11-15.md
- docs/reviews/preview-master-implementation-status.md
- docs/reviews/preview-readiness-2026-11-15.md
- infrastructure/previews/api.tf
- infrastructure/previews/backend.tf
- infrastructure/previews/network.tf
- infrastructure/previews/secrets.tf
- infrastructure/previews/validate_iam_actions.ps1
