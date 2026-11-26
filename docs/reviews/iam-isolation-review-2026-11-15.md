# IAM isolation verification — 2026-11-15

Status: **139/139 IAM simulation cases passed after inventory-based protection and removal of task-definition reads**.
No AWS role/policy/resource was created, attached, updated or deleted. No apply,
commit or push was performed. All fixes described below are local definitions.

## Evidence

- 139 actual AWS IAM SimulateCustomPolicy scenarios: **139 passed, 0 failed**.
- All 29 expected-allow cases and all 110 expected-deny cases passed.
- AWS Access Analyzer validated 12 complete policy documents with **zero errors
  and zero warnings**. This extends the earlier action-name-only validation.
- Preview regression suite including Docker isolation and inventory checks: **63 passed**.
- Official Terraform schema validation passed after the fixes. Updated official
  read-only plan: **89 additions, 0 changes, 0 deletions**.
- Read-only CloudFront inventory returned HTTP 200 and zero distributions.
- Preview S3 state prefix remained empty; no platform state was accessed.

Raw results: `docs/reviews/iam-isolation-results-2026-11-15.json`.
Policy snapshots: `docs/reviews/iam-simulation-policies.json`.

## What was tested

The first live launch exposed an unsupported scope for DescribeTaskDefinition.
See live-launch-task-definition-fix-2026-11-15.md. The runtime now caches its own
registered ARNs in preview state and does not receive that account-wide read
permission. Two additional negative scenarios cover the removed action. This
illustrates why simulation results do not replace actual service authorization.

Cases include preview versus platform CloudFront mutations and tagging;
preview versus platform ELB listeners/rules/target groups; ECS cluster and
task-definition scope; bounded execution-role creation; PassRole restricted to
ECS and preview roles; project-secret reads; own versus other-project logs;
permissions boundaries under deliberately overbroad identity grants; backend API
stage/method/API-ID restrictions; and negative platform probes for Secrets
Manager, DynamoDB, ECR, CodeBuild, state-bucket objects and EC2 termination.

The controller intentionally orchestrates all preview projects. It is not an
end-user identity. The backend must enforce Cognito ownership/admin permissions.
Project execution identities, not the controller, are tested for project-scoped
secret access. Applications have no task role in the runtime configuration.

## Three defects fixed locally

| Baseline finding | Correction |
| --- | --- |
| A platform task definition could be run in the preview cluster because its family matched livefolio-* | Runtime families, registration, reads, RunTask and tagging now use the environment-specific livefolio-dev-previews-* namespace |
| A project's execution role and boundary allowed writes to another project's log streams | Both identity policy and boundary now restrict application/proxy stream paths to the correct ProjectId |
| Task-definition deregistration was denied for the preview revision despite its apparent ARN scope | AWS does not support resource-level scope for DeregisterTaskDefinition. Workers no longer receive that destructive action. Unchanged task definitions are reused across restarts; metadata revisions are retained |

The initial baseline was 123/127. The final matrix includes additional namespace
and log-boundary cases. Tests verify that a restart reuses the existing definition
and a configuration change registers a new revision. Retaining revision metadata
does not retain running compute or ALB routes. An authorized operator may review
metadata cleanup later; workers are not granted account-wide deregistration.

## CloudFront tag takeover: baseline and correction

The domain lifecycle policy allows TagResource with the required request tags,
and StringEqualsIfExists checks on existing Workstream/Environment tags.
AWS's simulator confirms that an existing distribution with no ownership tags
can therefore be assigned preview ownership tags. Those tags would satisfy the
conditions used for later preview updates/deletion.

The original failing case was `retag existing untagged platform distribution`, where
expected deny evaluated **allowed**. Tagged platform distributions with
Workstream=Platform are denied. Existing resources missing that ownership key
cannot be assumed protected merely because they have other conventional tags.

This is a role-level authorization gap, not a demonstrated browser exploit:
application containers do not receive this worker's credentials, and the worker
code selects distributions from its project records. Nevertheless, it fails the
requirement that the worker identity cannot mutate unrelated platform resources.
There are currently no CloudFront distributions in this account, so no existing
platform distribution was changed or tested destructively.

The same TagResource permission is required by CreateDistributionWithTags.
Removing it or requiring an undocumented creation-context condition can break
normal provisioning. The local correction adds an explicit cloudfront:* Deny
for every supplied platform distribution ARN. It wins over ownership tags,
including missing or spoofed tags. The original case now passes, alongside five
additional protected-ID cases with spoofed preview tags. Normal preview creation
and tagging remain allowed in simulation.

Terraform requires an explicit protection list and an inventory-confirmation
flag (false by default). Its plan-only tests verify that missing confirmation
blocks the plan. The read-only `verification/platform_inventory.py` gate checks
that every non-preview or unowned distribution is listed, rejects foreign-account
and wildcard ARNs, and never retags/adopts resources. Today's real inventory is
empty, so the reviewed real plan uses [], not the synthetic test ARN.

**Operational requirement:** DK must tag platform distributions at creation
with Workstream=Platform and supply their ARNs for this protection list. Run the
inventory gate immediately before each approved plan/apply and update protection
before new platform resources can be exposed to this role. An ARN inventory does
not automatically protect arbitrary future unknown, untagged distributions; the
confirmation flag is an operator attestation, not an automatic Terraform scan.
Use a separate AWS account if that operational dependency is unacceptable.

Live service authorization acceptance remains pending deployment approval.

## Reproduction

1. Run `infrastructure/previews/export_iam_simulation_policies.ps1` with the
   official Terraform path, its existing provider data directory, and the local
   control package. It executes a plan-only Terraform test with representative
   computed ARNs, then uses the real AWS provider locally to render policy JSON.
   No managed resources are created. It copies the actual boundary expression,
   not a hand-written approximation of its permissions.
2. Run `.venv-preview/Scripts/python.exe apps/preview/verification/simulate_iam.py
   --output docs/reviews/iam-isolation-results-2026-11-15.json`.
3. The checker verifies source hashes, uses the real ProjectSecrets adapter with
   fake storage clients to capture its execution-role policy, validates documents,
   and invokes only read-only STS/Access Analyzer/IAM simulation APIs. It returns
   exit code 1 while any scenario or policy validation fails. Temporary AWS
   session credentials are held in process memory and are not printed or saved.

Representative ARNs are synthetic inputs, not claims that resources exist.
Simulation cannot establish live service request contexts, role trust behavior,
SCP/resource-policy effects, networking, or service-dependent authorization checks.
Live acceptance after explicit deployment approval is still required.

Updated local artifacts:

- C:/Users/User/AppData/Local/Temp/livefolio-control-iam-reviewed-20261115.zip
- C:/Users/User/AppData/Local/Temp/livefolio-official-preview-iam-review.tfplan
- Package SHA256: FEBEF0278724D072552065C06E5271AEB9ABC3A4474D56D4C040080B2D647DC2

References:

- [IAM custom simulation API](https://docs.aws.amazon.com/IAM/latest/APIReference/API_SimulateCustomPolicy.html)
- [ECS supported actions and resource scopes](https://docs.aws.amazon.com/service-authorization/latest/reference/list_ecs.html)
- [CloudFront tagging-on-create permissions](https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_CreateDistributionWithTags.html)
- [CloudFront supported condition keys](https://docs.aws.amazon.com/service-authorization/latest/reference/list_cloudfront.html)
