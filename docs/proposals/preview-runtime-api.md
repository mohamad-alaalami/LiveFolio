# Preview runtime integration contract

Status: implemented locally; deployment and end-to-end AWS acceptance pending.
Authoritative architecture: two VPCs, stage `dev`, IAM/SigV4, permanent domains.
Inspected application baseline: main commit d779f10 (2026-11-15).
Exact request/response schemas: `docs/contracts/preview-runtime.openapi.json`.
Tests compare that snapshot with the adapter and verify Gateway route coverage.

## Authentication and outputs

Main backend signs HTTPS requests with its EC2 instance role, region us-east-1,
service execute-api, including the temporary security token. Configure
`PREVIEW_API_BASE_URL` from `preview_api_endpoint` (includes `/dev`) and
`PREVIEW_API_REGION=us-east-1`. No browser AWS credentials or API calls.

All gateway routes require AWS_IAM. Terraform exports API ID, stage, endpoint,
and `backend_invocation_policy`. Its ARN format is
`arn:aws:execute-api:us-east-1:750544086628:<api-id>/dev/<METHOD>/<path>`.
Path parameters become wildcards only in IAM ARNs. There is one backend
credential chain, including admin calls; application authorization checks are
mandatory before signing. No platform role is created or changed by this stack.

## Agreed runtime behavior

- A portfolio visit prewarms all, the first N, none (manual), or no previews (disabled).
- N (`prewarmProjectCount`) is separate from soft limit M
  (`maxRunningContainersPerPortfolio`).
- At M, a requested project replaces the inactive least-recently-used preview.
  A never-visited preview uses `startedAt` as its LRU timestamp.
- If every running preview is actively viewed, `allowActiveOverflow=true` permits
  temporary overflow above M. Active previews are never evicted.
- Inactive previews stop after the configured 5–10 minute idle timeout.
- Browser heartbeat default is 30 seconds; sessions expire after 90 seconds.
- Visiting triggers prewarm but does not mark every preview actively viewed.
  A project is active only while a live visitor session identifies it as
  `activeProjectId`.
- Only the explicit Launch operation may start a stopped preview. A heartbeat
  only renews an already-running project and returns a conflict if it stopped.
- Each visitor session is bound to the ordered eligible project IDs supplied by
  the validated published portfolio. Launch and heartbeat reject other IDs.
- AWS public visits must also supply deploymentJobIds mapping every eligible
  project ID to the job selected by the published snapshot. Public launch must
  supply deploymentJobId matching that session binding. This prevents a draft
  build or secret update from silently changing a published preview. Missing or
  mismatched bindings fail closed. Owner/internal starts without visitor sessions
  may use the current active deployment, or explicitly select a historical job.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/v1/deployments` | Queue one repository/container build; 202 |
| `GET` | `/v1/deployments/{jobId}` | Read build state and immutable image reference |
| `GET` | `/v1/project-domains/{projectId}` | Read domain state without origin credentials |
| `POST` | `/v1/project-domains/{projectId}/retire` | Record retirement; backend must first check published references |
| `PUT` | `/v1/projects/{projectId}/secrets` | Save complete project secret snapshot; names/version only returned |
| `POST` | `/v1/projects/{projectId}/redeploy` | Pin new secrets using the existing image; no CodeBuild; 202 |
| `POST` | `/v1/projects/{projectId}/secrets/retention` | Release pins for versions no longer referenced by published snapshots |
| `POST` | `/v1/portfolio-visits` | Open an idempotent visitor session and prewarm eligible projects |
| `PUT` | `/v1/visitor-sessions/heartbeat` | Renew the session and identify the actively viewed project |
| `DELETE` | `/v1/portfolios/{portfolioId}/visitor-sessions/{sessionId}` | Close a browser session early |
| `POST` | `/v1/previews/start` | Launch a project and protect it through the visitor session |
| `POST` | `/v1/previews/stop` | Explicit admin/runtime stop |
| `GET` | `/v1/previews/{projectId}` | Read current preview state |
| `GET` | `/v1/runtime-policy` | Read global policy |
| `PUT` | `/v1/runtime-policy` | Update global policy in SSM Parameter Store |

The React browser must call HH's main FastAPI API, not this private service
directly. HH's backend validates public portfolio/project eligibility and user or
admin authorization before calling these operations with IAM service identity.

## Proposed request examples

```json
{
  "requestId": "unique-page-load-id",
  "portfolioId": "portfolio-123",
  "projectIds": ["project-1", "project-2", "project-3"],
  "deploymentJobIds": {"project-1":"job-one","project-2":"job-two","project-3":"job-three"}
}
```

```json
{
  "portfolioId": "portfolio-123",
  "visitorSessionId": "vs-issued-by-preview-service",
  "activeProjectId": "project-2"
}
```

An omitted/null `activeProjectId` means the visitor is on the portfolio but is
not currently inside a project preview.

## Deployment, secrets, and retirement

POST deployments uses version=1, requestId, portfolioDeploymentId, portfolioId,
projectId, repositoryUrl, revision, dockerfilePath, containerPort,
healthCheckPath, environmentVariables and secretNames. See DeploymentRequest in
apps/preview/livefolio_preview/models.py for exact bounds. Only HTTPS GitHub
repositories and repository-relative Dockerfiles are accepted. A requestId must
be retried with identical input. Response: requestId, jobId, projectId, state,
duplicate. Poll the job until IMAGE_READY or FAILED. IMAGE_READY is not domain
READY; check domain state separately. Deployment metadata includes commitSha and
imageUri on success, and safeFailureReason on failure.

PUT project secrets request:

```json
{"requestId":"unique-write-id","portfolioId":"portfolio-123","values":{"DATABASE_URL":"developer-demo-database-url"}}
```

Response: projectId, portfolioId, versionId, names. No values are returned.
The supplied object is a complete snapshot, not a patch. Omit removed keys in a
new snapshot; then deploy with the desired secretNames. Save secrets before
deployment; that deployment pins the current version and its project execution
role. Running tasks retain their original version after a secret save. For a
secret-only redeploy, POST `/v1/projects/{projectId}/redeploy` with requestId,
portfolioId and secretNames. It preserves the image/commit, pins the new secret
version and stops the old task. Launch again after stopping completes. Its
DeploymentAccepted response contains an IMAGE_READY configuration job; no
CodeBuild runs. Retrying preserves that version without stopping a newer task.
Secrets are runtime-only:
they are not build arguments or image content. The application can expose its
own injected values; LiveFolio cannot prevent this.

Deployment versions get retention labels so Secrets Manager cannot silently
garbage-collect secrets needed for rollback. AWS permits twenty staging labels
per secret. After publication/rollback history changes, the authorized backend
can POST secrets/retention with requestId, portfolioId and keepVersionIds (the
versions referenced by current and previous published snapshots). The service
also preserves the latest saved, active and running-task versions. Only
LiveFolio pin labels on other versions are removed, never AWS-managed labels.
The request is idempotent; the backend must derive keepVersionIds from trusted
database references, never an unchecked browser list. When pin capacity is
exhausted, redeploy fails safely until unused pins are released. Retained
versions are not silently discarded to make room.

Retirement body: requestId and portfolioId. The first accepted request records
seven days; retries preserve that deadline. It stops the current preview and
blocks launches. A successful valid redeploy within the window cancels
retirement, then rechecks CloudFront deployment readiness. After the deadline,
tasks stop, the distribution disables and propagates, then deletes. Project
secret deletion is scheduled with its own seven-day recovery period; execution
roles are removed. A deleted project ID is a permanent tombstone: create a new
project ID for a new deployment. Domains are never transferred.

PreviewAction body: requestId, portfolioId, projectId, visitorSessionId for
public launch; admin stop may omit visitorSessionId. Launch response includes
projectId, portfolioId, state, previewSessionId, previewUrl and optional safe
failure reason. Only READY should be embedded. STOPPING means cleanup is in
progress; a new task is not started until it completes. Heartbeats never start
a stopped task. DELETE visitor session returns 204.

Errors: 403 denied, 404 absent, 409 conflict/not ready/control busy, 422 invalid
input, 503 upstream unavailable. Retriable requests use the original IDs and
backoff with jitter. Validation errors never echo inputs. GET/PUT policy and
POST stop require a backend-verified admin. Stop accepts a normal PreviewAction.

## Backend changes required (Haidar/Malek)

- apps/api/admin.py: existing SigV4 client is compatible; configure the endpoint
  and region outputs. Keep owner/admin checks before privileged calls.
- apps/api/project_variables.py: add an owner-authorized secret submission flow;
  never return saved secret values or store them as ordinary draft variables.
  Persist version receipts and coordinate retention after published-reference
  changes so active/previous snapshot secrets remain protected.
- apps/api/project_builds.py: currently sends secretNames=[]; populate approved
  names after secret submission. Use the configuration redeploy endpoint for
  secret-only updates, store the returned configuration job ID as the selected
  deployment, and preserve the same request ID on retries.
- apps/api/public_previews.py: domain/status/heartbeat calls remain compatible.
  For visits, resolve each published snapshot deployment to its stored build or
  configuration job ID and send deploymentJobIds. Send that job ID as
  deploymentJobId for launch. Do not substitute the latest draft build. Existing
  main lacks these bindings and will receive conflicts until updated. Keep
  project/session checks, same-origin controls, and retry busy/not-ready calls.
- Project retirement business logic: explicitly confirm that no published
  snapshot references the project before signing retirement. This remains an
  external application dependency; infrastructure cannot query platform RDS.

## Confirmed delivery strategy

The public portfolio embeds the project's permanent CloudFront domain in a
sandboxed iframe. No custom domain is required:

```text
Visible address:  LiveFolio's CloudFront portfolio address
Iframe source:    https://d<permanent-project-domain>.cloudfront.net
```

Each distribution injects X-Livefolio-Route. The ALB matches the token and
forwards to a pinned trusted proxy inside the Fargate task. That proxy removes
the header before forwarding to the application. Neither container has task
IAM credentials; both drop all capabilities. Application and proxy have separate
PID/filesystem namespaces. The runtime event worker attaches temporary routing;
the reconciler repairs missed events, marks healthy targets READY and stops idle
tasks. Stopped tasks release routing while retaining their project domain. Projects must
permit LiveFolio iframe embedding through their CSP and must not send
`X-Frame-Options: DENY`.
