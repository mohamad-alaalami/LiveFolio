# Application integration readiness

The application-to-preview connections are implemented alongside unchanged DK
foundation code from main 3dd24cd. This revision does not deploy or create a second
platform stack. EC2/RDS/frontend hosting/media resources and the backend instance
role are absent from the currently published platform Terraform and remain DK's
deployment dependency.

Implemented: selected deployment bindings on public visits/Launch; owner-scoped
secret staging and a UI that never retrieves saved values; configuration-only
redeploy selection; durable build status/retry/retirement/retention coordination;
protection of both publication slots; late-build result protection; and cleanup
eligibility for projects with secrets but no successful build/domain.

The existing Cognito owner/admin checks and public project eligibility remain in
place. Portfolio rollback continues to change presentation while the current
successful explicit project deployment selects runtime artifacts. Plain secret
values are never stored in platform PostgreSQL. Only names and version receipts
are stored there. No platform IAM boundary, VPC, Cognito resource or state was
changed in AWS.

Local verification:

- 49 backend tests against disposable PostgreSQL, including retries and a new
  event arriving during reconciliation.
- 64 preview tests including Docker isolation.
- 139 AWS IAM simulations and complete policy validation passed.
- 76 platform contract tests and environment-manifest check.
- 32 JavaScript tests and both production builds.
- Browser E2E: sign in via fixture, save/recover draft, save secrets, clear secret
  inputs, redeploy with no extra build, publish, owner isolation, in-page Launch,
  and unpublish. AWS/Cognito adapters in this browser test are simulated.
- Fresh backend Docker image build and real container /health response.

GitHub CI is checked after publishing this revision. The deployed preview Lambda
must receive the secret-only retirement update before enabling platform sync.
The actual platform must then run migration 0006_preview_sync and set
PREVIEW_SYNC_ENABLED=true. Tests default that process off; no local untracked
background worker is required.

Exact configuration, IAM routes, deployment order, secret-retention semantics
and remaining full-site acceptance are in
docs/integration/platform-preview-handoff-2026-11-15.md. The browser test is not
evidence of a deployed website or of production Cognito/database integration.
