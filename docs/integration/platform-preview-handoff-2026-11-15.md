# Platform ↔ preview integration

The preview stack is live in us-east-1. Platform foundation from main 3dd24cd is
preserved unchanged. DK's current stack contains networking/Cognito, but not EC2,
RDS, media/frontend hosting or the backend instance role; those remain his work.
No platform state or platform AWS resource was modified for these app changes.

## Runtime configuration for DK

Backend container port: 8000; health: GET /health. Run migrations before serving
requests, using the existing Alembic command. New revision: 0006_preview_sync.
The runtime database role needs DML access to preview_sync_jobs as well as the
existing tables. No credentials belong in Terraform inputs, image layers or logs.

```text
PREVIEW_API_BASE_URL=https://yjnjp1r95b.execute-api.us-east-1.amazonaws.com/dev
PREVIEW_API_REGION=us-east-1
PREVIEW_SYNC_ENABLED=true
MONITORING_PREVIEW_CLUSTER_NAME=livefolio-dev-previews
MONITORING_AWS_REGION=us-east-1
```

Configure DATABASE_URL from the platform's Secrets Manager delivery, Cognito's
existing issuer/client/admin group, private media/video buckets, and the backend
EC2 instance/log-group monitoring fields. Root .env.example lists every variable.
For frontend builds set VITE_COGNITO_DOMAIN and VITE_COGNITO_CLIENT_ID to DK's
pool/client outputs. Leave VITE_PORTFOLIO_DOMAIN empty while using the platform
CloudFront domain; public portfolios use /p/<name> on that same site.

The browser calls /api on its own origin. CloudFront must route /api/* to the
backend with Authorization, query strings and all required HTTP methods, without
caching. SPA routing must not turn backend 4xx/5xx errors into index.html.
Register the exact HTTPS website root (with trailing slash) in Cognito's callback
and logout lists. No CORS workaround or frontend AWS credentials are required.

Attach docs/contracts/preview-backend-invocation-policy.json to the approved EC2
role. All 15 routes use AWS_IAM; signing service execute-api, region us-east-1,
API ID yjnjp1r95b, stage dev. The backend must not assume a preview worker role.
No VPC peering or access to the preview state bucket is needed. Admin versus owner
authorization remains enforced by the backend's Cognito checks.

Preview CloudWatch-log reads need DK's separately reviewed boundary exception;
the integration does not weaken that boundary or grant direct runtime/state access.
When DK creates a platform CloudFront distribution, supply its ARN to the preview
stack's protected-platform inventory before exposing it to preview identities.
Tag it Workstream=Platform at creation. The two stacks retain separate ownership.

## Application behavior connected

- Public visit and Launch resolve job IDs from the current successful selected
  deployments, restricted to projects in the active published snapshot. Draft-only
  projects cannot be launched. Portfolio rollback still changes presentation;
  runtime remains selected by explicit successful Deploy/Redeploy, as agreed in
  CONTRACTS.md. Failed drafts/builds do not replace a working runtime.
- Heartbeats remain outside the untrusted project iframe, in LiveFolio's public
  preview component. They cannot launch a stopped project.
- Project secrets have separate owner-authenticated GET names / PUT values routes
  at /api/portfolio/projects/{id}/secrets. GET never returns values. PUT stages
  names/version receipts; only the preview API receives plaintext transiently.
  Saving replaces the set. Clearing the selection affects only the next explicit
  deployment; old versions remain available to existing deployments.
- Deploy automatically chooses the configuration-only preview route when only
  secrets changed. Repository/source/ordinary-variable changes still use a build.
- A durable per-project Postgres outbox resumes submitted jobs, refreshes pending
  status, releases unused secret-version pins and requests retirement only when
  neither publication slot references the deleted project. It survives browser
  closure and transient API failures. Multiple backend processes use leases and
  row locks; a new event arriving during synchronization is not lost.
- Latest staged, current and pending secret versions are retained; the preview
  service additionally protects active/running versions. Project retirement uses
  the existing seven-day window. Secret-only projects can retire without creating
  a distribution just for cleanup.

PREVIEW_SYNC_ENABLED must be true in the real backend deployment. It defaults
false for local development/tests, and no untracked background process is needed.
Failure events log only fixed event names, never request payloads or secrets.

## Verification and deployment order

Run the PostgreSQL backend suite, browser E2E, preview suite and platform contract
checks. The browser test includes secret staging and a no-build redeploy; its AWS
adapter is simulated. That is separate from the earlier real AWS sample test.

Publish the integration changes and pass CI. Apply the preview Lambda update for
secret-only retirement, then deploy DK's remaining platform resources, migrations
and app configuration. Verify real Cognito sign-in and ownership, publish a real
portfolio, build/launch a public project inside it, close the view and verify idle
shutdown. Full-site acceptance requires DK's remaining deployment modules.
