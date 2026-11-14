# Preview runtime API proposal for HH review

> Status: **PROPOSED — HH + Hijazi + Mohamad approval required before integration.**
> Authentication and public delivery/routing remain `UNDEFINED` in `CONTRACTS.md`.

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

## Proposed private endpoints

| Method | Path | Purpose |
| --- | --- | --- |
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
  "projectIds": ["project-1", "project-2", "project-3"]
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

## Confirmed delivery strategy

The team selected a sandboxed iframe backed by a pre-created CloudFront HTTPS
slot because no custom domain is owned:

```text
Visible address:  LiveFolio's CloudFront portfolio address
Iframe source:    https://d<slot>.cloudfront.net
```

Ten CloudFront distributions form a reusable slot pool. Each distribution adds
an origin-only `X-Livefolio-Route` token permanently assigned to the project. An ECS RUNNING event registers the task's
private IP in a target group and adds the corresponding ALB header rule. The
scheduled reconciler marks healthy targets READY and stops idle tasks. An ECS
STOPPED event removes the rule/target group and releases the slot. Projects must
permit LiveFolio iframe embedding through their CSP and must not send
`X-Frame-Options: DENY`.
