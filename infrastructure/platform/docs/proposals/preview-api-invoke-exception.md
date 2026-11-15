# Proposal: does the backend need an exception in the permissions boundary to call the preview API?

> **Status: proposal for review. Nothing in IAM has been changed.** The permissions boundary in [iam_boundaries.tf](../../iam_boundaries.tf) is untouched and the deployed policy still has its first version. This document answers the question with evidence and asks for one decision.
>
> Placeholders: `<account-id>`, `<api-id>`, `<stage>` and `<environment>` stand for real values that are not recorded here.

## Short answer

**No exception is needed** for the design in use today: the backend's EC2 instance role calls the preview API with `execute-api:Invoke`. The boundary does not block that call.

An exception is needed only in two other cases, described below. Neither applies yet, and I recommend not adding either until it does.

| Case | Exception needed in the boundary? | When |
| --- | --- | --- |
| **A.** Backend invokes the preview API directly with its instance role (what `admin.py` and `project_builds.py` do today) | **No** | Now |
| **B.** Backend assumes separate "normal" and "admin" invoke roles that the preview stack defines | Yes: `sts:AssumeRole` on exactly those roles | Only if the team chooses this design |
| **C.** Backend reads preview logs for the admin monitoring page (A27) | Yes: read-only log actions on one log group | **Now real**: A27 is merged (`apps/api/monitoring.py` reads `MONITORING_PREVIEW_OPERATIONS_LOG_GROUP` with `logs:FilterLogEvents`). Needed once that variable is set |

## Evidence

**The boundary as deployed.** I fetched the live default version (v1) of `livefolio-dev-platform-permissions-boundary` and ran `iam simulate-custom-policy` with it as the permissions boundary and an identity policy that allows exactly the action and resource tested. The simulator is read-only and attaches nothing.

| Test | Result |
| --- | --- |
| Invoke `arn:aws:execute-api:us-east-1:<account-id>:<api-id>/$default/POST/v1/deployments` | **allowed** |
| Same call, if AWS evaluated an `aws:ResourceTag/Workstream = Previews` tag on the API | explicitly denied |
| `sts:AssumeRole` on `arn:aws:iam::<account-id>:role/livefolio-<environment>-previews-api-invoke` | **explicitly denied** (matches the preview role-name pattern) |
| `sts:AssumeRole` on a platform role (control) | allowed |
| `logs:FilterLogEvents` on the preview task log group | **explicitly denied** |
| `ssm:GetParameter` on a preview SSM parameter | **explicitly denied** |
| `s3:PutObject` on a platform bucket (control) | allowed |

**Why the second row does not happen in practice.** The boundary's tag-based deny only fires when a call carries `aws:ResourceTag/Workstream`. AWS's [Service Authorization Reference for API Gateway (`execute-api`)](https://docs.aws.amazon.com/service-authorization/latest/reference/list_amazonapigateway.html) lists a single condition key for `Invoke`: `execute-api:viaDomainArn`. There is no resource-tag key, so a tag on the preview API (including `Workstream=Previews` from the preview stack's default tags) cannot trigger the deny. The boundary's name-based deny has no `execute-api` pattern either.

This is data about how AWS evaluates the call, checked with a simulator, not a test against the real API. The real API does not exist yet. The first real invocation must be tested (see below).

## What the backend role needs (case A)

An ordinary identity policy on the backend role, with exact ARNs and no wildcard on method or path. Today the backend code calls these routes:

| Route | Called from |
| --- | --- |
| `POST /v1/deployments` | `project_builds.py` (developer deploy) |
| `GET /v1/deployments/*` | `project_builds.py` (deployment status) |
| `GET /v1/runtime-policy`, `PUT /v1/runtime-policy` | `admin.py` |
| `GET /v1/previews/*`, `POST /v1/previews/stop` | `admin.py` |

```json
{
  "Effect": "Allow",
  "Action": "execute-api:Invoke",
  "Resource": [
    "arn:aws:execute-api:us-east-1:<account-id>:<api-id>/<stage>/POST/v1/deployments",
    "arn:aws:execute-api:us-east-1:<account-id>:<api-id>/<stage>/GET/v1/deployments/*",
    "arn:aws:execute-api:us-east-1:<account-id>:<api-id>/<stage>/GET/v1/runtime-policy",
    "arn:aws:execute-api:us-east-1:<account-id>:<api-id>/<stage>/PUT/v1/runtime-policy",
    "arn:aws:execute-api:us-east-1:<account-id>:<api-id>/<stage>/GET/v1/previews/*",
    "arn:aws:execute-api:us-east-1:<account-id>:<api-id>/<stage>/POST/v1/previews/stop"
  ]
}
```

The preview service also implements visitor sessions, heartbeat, launch and domain retirement routes. The backend does not call them yet, so they are not granted. Each is added when the code that calls it is merged.

The routes and ARNs above need the real API ID and stage from the preview stack, which does not exist yet. The boundary needs no change for this policy.

### Security implications of case A

- **One identity, two privilege levels.** The backend code signs with one credential chain (no role assumption). The same role therefore can invoke both developer and admin routes. The admin/developer distinction is enforced by the application (the Cognito `admins` group check), not by AWS IAM. A compromised backend could call the admin routes directly. Mitigations: exact ARNs, AWS Budget alerts, and the preview service's own runtime limits.
- **The invoke permission is the whole integration.** It needs no VPC connectivity, which is why the two VPCs stay disconnected.
- **Instance role credentials.** The backend should require IMDSv2 on its EC2 instance, so a request-forgery bug in the application cannot read the role credentials with a simple GET.

## Case B: if the team wants AWS-level separation of admin and developer routes

This needs a code change in the backend (an `sts:AssumeRole` step before signing), a trust policy on each preview-owned invoke role that names the backend role, and one exception in the boundary. Role names are predictable (`livefolio-<environment>-platform-<component>`), so the trust policy needs no output from this stack.

The exception: the boundary's role-name pattern `arn:aws:iam::*:role/livefolio-*-previews-*` is currently denied for every action. To allow assumption, the IAM-role entry would move out of `DenyPreviewNamedResources` into its own statement:

```json
{
  "Sid": "DenyPreviewIamRolesExceptAssume",
  "Effect": "Deny",
  "NotAction": ["sts:AssumeRole"],
  "Resource": ["arn:aws:iam::*:role/livefolio-*-previews-*"]
}
```

Security implications:

- **The boundary can no longer prevent the assumption of any preview role.** IAM cannot subtract two exact role names from a pattern, so this opens `sts:AssumeRole` for the whole `livefolio-*-previews-*` namespace at the boundary level. The remaining controls are the backend role's identity policy (which would list only the two invoke role ARNs) and each target role's trust policy.
- **Today those trust policies name only AWS services** (`lambda.amazonaws.com`, `ecs-tasks.amazonaws.com`, `codebuild.amazonaws.com`), so the backend could not assume the powerful preview roles even with the boundary open. A future change that adds a trust relationship to one of them would silently become reachable.
- Judgement: the extra separation is real but small, since the same backend process holds both roles. I recommend case A unless the team decides AWS-level separation is required.

## Case C: preview logs for the admin monitoring page (A27)

A27 is now merged. `apps/api/monitoring.py` calls `logs:FilterLogEvents` (one hour back, at most 25 events, application error events only) on the group named by `MONITORING_PREVIEW_OPERATIONS_LOG_GROUP`, so the backend role needs to read **one preview log group**. The boundary denies that today (`/livefolio/<environment>/preview*`). The exact group is not yet decided: it is the preview stack's operations log group, to be named by Hijazi. The log-group entries would move into their own statement with `NotAction` limited to read actions:

```json
{
  "Sid": "DenyPreviewLogsExceptRead",
  "Effect": "Deny",
  "NotAction": ["logs:DescribeLogStreams", "logs:GetLogEvents", "logs:FilterLogEvents"],
  "Resource": [
    "arn:aws:logs:*:*:log-group:livefolio-*-previews-*",
    "arn:aws:logs:*:*:log-group:/livefolio/*/preview*"
  ]
}
```

Security implications: the log group holds output from untrusted, user-supplied containers. Reading it gives the platform admin interface content it does not control, which can include anything an application prints, including secrets if a project logs them. The read stays admin-only through the application check, and the identity policy would name the one log group. Decide this when A27 starts.

## Recommendation and decision requested

1. **Do not change the boundary.** Case A needs no exception.
2. **Approve case A** as the integration design: the backend instance role gets the exact-ARN invoke policy above once the preview API exists, plus IMDSv2 on the instance.
3. **Defer case B** until the team asks for it. **Case C is now needed** as soon as the monitoring page is pointed at a real preview log group: I'd approve it then, with an identity policy naming that one log group, and not before.
4. **Correct one comment.** [iam_boundaries.tf](../../iam_boundaries.tf) says the backend's call to the preview API is blocked "by design" until an exception is added. The testing above shows that is not the case for `execute-api:Invoke`. I left the file untouched; the comment should be corrected together with the next approved change to the boundary, since editing it changes no behavior.

## Verification once the API exists

- Re-run the simulation with the real API ID and stage, and add it to the plan checks as a regression test.
- Make one signed request from the EC2 role to a read-only route (`GET /v1/runtime-policy`) and confirm a 200, not a 403.
- Confirm an unsigned request and a request from another role are refused by the API.
