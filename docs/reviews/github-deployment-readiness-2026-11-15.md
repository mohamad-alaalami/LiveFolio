# GitHub deployment readiness — 2026-11-15

Read-only review of origin/main d779f109c2c5b81870c84149c886e4f345d88c39,
open PR #98, open work-board issues, CI results/logs, root architecture/contracts,
and backend preview integration. No push, merge, workflow change or deployment.

## Decision

Full application integration is not ready. Local preview infrastructure can be
prepared for isolated AWS acceptance, subject to the reviewed costs, deployment
approval and the team's release gate. Successful local checks do not establish
that the GitHub PR contains those changes or passes CI.

## Findings

1. PR #98 is still draft at 433603b. The latest local IAM, Lambda API,
   dedicated-network, secret and recovery changes are uncommitted/unpushed.
   Latest main CI succeeded (run 43635919748), but PR head CI failed
   (run 43613070314, job 132502149364). Logs identify missing Rolldown Linux
   native/optional bindings during web landing tests; build/smoke steps skipped.
2. A non-mutating merge-tree check of committed HJ against current main reports
   a package.json conflict. It does not test merging the uncommitted work.
   Reconcile in an isolated checkout, preserve all local work, then run required
   checks against the exact candidate revision before publishing/deploying it.
3. Main's project_variables.py stores and returns environment values from
   PostgreSQL. project_builds.py sends environmentVariables and secretNames=[].
   Backend integration must distinguish secrets, submit them to the preview
   secret API, retain names/version receipts, and support configuration-only
   redeploy. Do not submit real secrets through the current plain-variable flow.
4. public_previews.py sends projectIds on visit and no deploymentJobId on launch.
   It must bind launches/prewarming to published deployment versions per the
   reviewed preview API; otherwise fallback/latest-image behavior cannot prove
   two-slot rollback/version correctness.
5. Main's local project retirement has no preview retirement/secret-retention
   API integration. Owners must coordinate no-published-reference checks and
   retained secret-version sets before automated cleanup is end-to-end ready.
6. DK's actual EC2 backend role ARN and invocation-policy attachment remain
   integration dependencies. Endpoint/stage/route policy outputs come from the
   preview apply. No peering or platform database access is required.
7. CONTRACTS.md remains a review draft. Issues #54/#64/#66 require approved
   contracts and AWS evidence; #73 requires approved workflow/owners for apply.
   No PR approval review was returned by the reviews API. Do not treat open
   issues or green main CI as acceptance of the unpublished preview changes.

## Current local evidence

62 preview tests including Docker; 137/137 AWS IAM simulations; official Terraform
validation and read-only plan (89 add, 0 change, 0 delete). See the linked local
IAM/readiness reports. Gross light-use cost model is $32–$42/month plus active
tasks/traffic and platform charges. No fixed hard spend cap is implemented.

## Next sequence

Prepare the reconciled, reproducible preview revision and resolve PR CI;
coordinate the listed backend contracts and platform IAM identity; obtain the
required owner/workflow deployment signoff; apply only the preview state; run
isolated build/start/routing/stop/security/retirement acceptance; then integrate
the full platform. Record actual outcomes before closing AWS proof issues.
