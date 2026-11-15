# Preview implementation status — 2026-11-15

Historical intermediate progress below. Superseded by the consolidated report:
`docs/reviews/preview-readiness-2026-11-15.md` and the current API contract.

Authoritative brief: final master preview infrastructure instructions supplied
on 2026-11-15. All changes are local. No AWS mutation, remote-state initialization,
commit, push, or PR change is authorized or performed for this stage.

## Implemented locally in this stage

- Dedicated 10.50.0.0/16 VPC and two public /24 subnets across availability zones;
  Internet Gateway and routes; no platform VPC inputs, peering, NAT, or private subnets.
- Approved S3 backend and preview-only key with lockfile configuration. Backend
  initialization was explicitly disabled during local checks.
- Correct CloudFront IAM creation action and tagging permission; required Project,
  Environment and Workstream tags; mutation resource-tag restrictions.
- API Gateway HTTP API definitions, dev stage, explicit AWS_IAM routes, Lambda
  hosting, runtime configuration, invocation-policy output, and Mangum adapter.
- Linux/Python 3.12 package builder for local use.
- Missing deployment creation timestamp corrected.
- Retirement requests preserve an existing retirement deadline; cleanup checks
  the recovery deadline; retirement handles domains not yet created; redeploy
  recovery waits for CloudFront reconciliation rather than assuming READY.

## Latest-main integration inspection

Inspected remote main at d779f10. Main already has a SigV4 client in
apps/api/admin.py and published-project/session checks in apps/api/public_previews.py.
Build operations live in apps/api/project_builds.py. These application-owned
files were inspected through Git and were not modified.

The platform single instance role needs the invocation-policy output, including
admin routes because application-level authorization distinguishes admins.
No separate admin AssumeRole flow is assumed. Backend deployment configuration:
PREVIEW_API_BASE_URL = preview_api_endpoint; PREVIEW_API_REGION = us-east-1.

## Outstanding before readiness

- Complete project secrets API, version pinning, execution-role isolation and
  secret retirement; current secretNames metadata does not inject secrets.
- Remove origin credentials before requests reach untrusted application code;
  current routing-token exposure means origin isolation is not proven.
- Restrict ELB mutations and prevent CloudFront ownership-tag takeover.
- Conditional/transactional lifecycle updates and distributed concurrency control.
- Recover ALB attachment partial failures and reject stale ECS events.
- Official Terraform checks, IAM validation, reviewed resource plan and current
  complete cost calculation. OpenTofu validation is not a substitute.
- Backend owners must implement/confirm secret submission and retirement
  eligibility checks; no published snapshot may reference a retired project.

This document is progress evidence, not a deployment-readiness approval.
