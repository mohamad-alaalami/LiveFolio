# Backend hosting, publishing and site delivery (platform stack)

> **Status: implemented and planned, not applied.** Everything here is Terraform in `infrastructure/platform/` on the same state as the network and Cognito (`platform/dev/terraform.tfstate`), plus application changes in `apps/api` and `apps/web`. Nothing described below exists in AWS until the plan is approved and applied.

## Architecture

```
Browser ──HTTPS──► CloudFront (*.cloudfront.net)
                     ├─ /*           ► S3 frontend bucket   (private, origin access control)
                     ├─ /published/* ► S3 published bucket  (private, origin access control)  ◄─ no backend
                     ├─ /api/*, /health ► VPC origin (HTTP :8000, private network) ► backend EC2
                     │                                         private application subnet, no public address
Backend EC2 ──► RDS PostgreSQL (isolated subnets, no route out)
Backend EC2 ──HTTPS──► NAT instance (public subnet) ──► Cognito keys, ECR, S3, SSM, preview API Gateway (SigV4)
Backend EC2 publishing worker ──► S3 published bucket + CloudFront invalidation
Visitor "Launch" ──► /api/public/.../preview/* ──► backend ──► Hijazi's API ──► Fargate (his existing flow)
```

Three subnet kinds in the platform VPC (`10.40.0.0/16`):

| Subnets | CIDRs | Route to the Internet | Holds |
| --- | --- | --- | --- |
| public (existing) | 10.40.0.0/24, 10.40.1.0/24 | Internet gateway | the NAT instance |
| **private-app (new)** | 10.40.20.0/24, 10.40.21.0/24 | default route to the NAT instance | the backend |
| private-isolated (existing, unchanged) | 10.40.10.0/24, 10.40.11.0/24 | **none** | RDS |

The database keeps its own route table without a default route and its security group has no outbound rule. The plan checker refuses any plan that routes the isolated subnets anywhere.

## What the plan adds

| Piece | Resources | Files |
| --- | --- | --- |
| Database | RDS PostgreSQL 17 `db.t4g.micro`, 20 GiB gp3 (to 50), private, TLS required, 7-day backups, deletion protection, generated password in Secrets Manager | [rds.tf](../rds.tf) |
| Registry | ECR repository, immutable tags, scan on push | [ecr.tf](../ecr.tf) |
| Backend host | `t3.small`, private subnet, **no public address**, IMDSv2 only, encrypted disk, no SSH, Session Manager, Docker + systemd | [backend_host.tf](../backend_host.tf), [backend-host/](../backend-host/) |
| NAT | `t4g.nano` in a public subnet, Elastic IP, source/destination check off, HTTPS-only forwarding, status alarms that notify (automatic recovery deferred), Session Manager | [nat.tf](../nat.tf), [nat-host/](../nat-host/) |
| Instance roles | Backend role and NAT role, both with the platform permissions boundary | [backend_iam.tf](../backend_iam.tf), [nat.tf](../nat.tf) |
| Storage | Three private S3 buckets: `frontend`, `media` (uploads), `published` (static portfolios) | [storage.tf](../storage.tf), [published.tf](../published.tf) |
| Delivery | CloudFront: frontend, `/published/*`, `/api/*` and `/health` through a **VPC origin**, single-page-app fallback function | [cdn.tf](../cdn.tf), [cdn/spa-fallback.js](../cdn/spa-fallback.js) |
| Sign-in | The CloudFront address is added to the Cognito app client callback and logout URLs | [locals.tf](../locals.tf) |
| Monitoring | Log group, two metric filters, 12 alarms, SNS topic, host recovery | [alarms.tf](../alarms.tf) |
| Deployment | `scripts/deploy-backend.ps1`, `scripts/deploy-frontend.ps1` | [scripts/](../scripts/) |

CloudFront VPC origin support was checked before implementing it (AWS CloudFront Developer Guide, "Restrict access with VPC origins"): an EC2 instance in a private subnet is a supported origin; the VPC needs an internet gateway attached (ours has one); the subnet needs a free IPv4 address; both our Availability Zones (`use1-az1`, `use1-az2`) are supported (only `use1-az3` is not); HTTP to the origin is allowed; there is no extra charge for VPC origins. CloudFront creates a managed interface in the subnet, and the existing backend security group rule (CloudFront origin-facing prefix list, port 8000) admits it. Creating the origin takes up to 15 minutes. The documentation does not state that the origin port can be arbitrary; the first apply proves it (see blockers).

## One Publish action

There is no Deploy button for owners. `POST /api/portfolio/publication` freezes the draft into a snapshot and creates a job; it returns **202 at once**. A worker inside the API process (`PUBLISH_WORKER_ENABLED=true`, leased jobs in PostgreSQL, safe across restarts and several processes) does the rest. The owner's screen polls `GET /api/portfolio/publication` for progress.

1. **Plan the builds.** For every live project in the snapshot, `ensure_deployment` compares the project's settings with the request that produced its current image. Same settings: reuse the image. Only the secrets changed: a configuration-only redeploy (no image build). Otherwise one build is requested through Hijazi's existing API (`POST /v1/deployments`). A different build already running makes the job wait.
2. **Wait for the builds** (queued, validating, building). Publishing is **all-or-nothing**: if any project cannot be built (or is incomplete) the job fails once the other builds have finished, and the message names every failing project with the preview service's safe failure reason. A first publication stays unpublished; an update leaves the previous version, its files and every working image exactly as they were (images that did build are kept, so the retry only rebuilds what failed). A job older than 45 minutes fails as timed out.
3. **Publish.** Copy each referenced image or video from the private media bucket (server-side copy) to `published/<name>/media/`, replace `published/<name>/site.json` (one S3 write: this is the moment the version becomes public), invalidate that path in CloudFront, flip the published slot in PostgreSQL (the existing two-slot algorithm), delete media no version references.
4. **Repair.** Whenever a job fails or an owner or admin changes the state, a `sync` job re-projects PostgreSQL to the files, so the files cannot stay different from the database.

| Action | Effect |
| --- | --- |
| Republish | New job; unchanged projects keep their image |
| Rollback | Slot flips in the database at once, then a `sync` job rewrites `site.json` from the other version (its media was kept) |
| Unpublish | Database flag, then `sync` deletes the portfolio prefix (offline first, then media) |
| Admin disables or restores | Same `sync` |

A visitor opens `/p/<name>`: CloudFront serves the app shell (single-page-app fallback), the page reads `/published/<name>/site.json` and its media from S3 through CloudFront. The backend is not called for presentation. **Launch** still goes through the backend and Hijazi's service unchanged (`/api/public/portfolios/<name>/preview/*`, visitor sessions, heartbeat, idle shutdown, the permanent per-project CloudFront address). Opening a portfolio that has live projects also sends one visitor-session request to the backend, which is how the existing prewarming works; it is project control, not presentation.

Local development has no CDN: without `VITE_PUBLISHED_BASE` the page reads the API, and `PUBLISHED_DIR` replaces the bucket.

## Backend start-up and health

1. cloud-init installs Docker and writes the scripts from `backend-host/`; no secret is in user data. The install is retried until the NAT route works.
2. `run-backend.sh` (systemd service): reads the image tag and configuration from Parameter Store, logs in to ECR, pulls the image, builds `DATABASE_URL` in memory from the RDS secret (password URL-encoded, `sslmode=require`), runs `python -m alembic upgrade head` (includes `0006_preview_sync` and `0007_publish_pipeline`), starts the container read-only with no capabilities, logs to CloudWatch. Until the first image exists the service retries every 30 seconds.
3. A timer calls `GET /health` every minute and restarts the service after three failures. A CloudWatch alarm recovers the instance if the hardware check fails.
4. A release is a new image tag: `deploy-backend.ps1` pushes it, sets the `image-tag` parameter and restarts the service.

The runtime also receives `DATABASE_SECRET_ARN` through Parameter Store. A shared
connection factory uses the startup credentials until a connection fails, then
reads the current RDS secret and retries connection establishment once. Concurrent
requests and workers share the refreshed credentials; a ten-second cooldown
bounds Secrets Manager traffic during an outage. No SQL or transaction is retried.
The host still obtains fresh credentials for migrations on every startup.

`GET /health` is deliberately a liveness probe. `GET /api/ready` additionally
checks PostgreSQL with a lightweight query and returns 503 if unavailable. Use
readiness for end-to-end checks and alerts, not automatic container restarts
on database outages. Both are reachable through the existing CloudFront routes.

## Configuration the backend receives

From Parameter Store under `/livefolio/dev/platform/backend/env/` (not secret) except `DATABASE_URL`.

| Variable | Value |
| --- | --- |
| `COGNITO_ISSUER`, `COGNITO_CLIENT_ID`, `COGNITO_ADMIN_GROUP`, `COGNITO_ADMIN_SUBJECT` | The deployed pool, client, `admins` group and exact approved administrator subject |
| `DATABASE_URL` | Built at start-up from the generated RDS credentials |
| `DATABASE_SECRET_ARN` | ARN of the same RDS-managed secret; used for runtime credential refresh |
| `RESERVED_PORTFOLIO_SUBDOMAINS` | `www,api,app,admin,auth,preview` |
| `PORTFOLIO_MEDIA_BUCKET`, `PROJECT_VIDEO_BUCKET` | The media bucket |
| `PUBLISH_WORKER_ENABLED`, `PUBLISHED_BUCKET`, `PUBLISHED_DISTRIBUTION_ID` | `true`, the published bucket, the distribution |
| `PREVIEW_API_BASE_URL`, `PREVIEW_API_REGION`, `PREVIEW_SYNC_ENABLED` | `https://yjnjp1r95b.execute-api.us-east-1.amazonaws.com/dev`, `us-east-1`, `true` (verified deployed on 2026-11-16; configurable through `preview_api_id`) |
| `MONITORING_AWS_REGION`, `MONITORING_EC2_INSTANCE_ID`, `MONITORING_PLATFORM_LOG_GROUP`, `MONITORING_PREVIEW_CLUSTER_NAME` | `us-east-1`, the host, `/livefolio/dev/platform/backend`, `livefolio-dev-previews` |
| `MONITORING_PREVIEW_OPERATIONS_LOG_GROUP` | `/livefolio/dev/control-api` (read-only, see below) |
| `MONITORING_PREVIEW_TASK_LOG_GROUP` | `/livefolio/dev/preview-tasks` (read-only, see below) |

Frontend build (set by `deploy-frontend.ps1`): `VITE_COGNITO_DOMAIN`, `VITE_COGNITO_CLIENT_ID`, `VITE_PUBLISHED_BASE=/published`; `VITE_PORTFOLIO_DOMAIN` empty.

## Backend IAM (verified against the live boundary)

Exact resources throughout: ECR pull for one repository; one secret; two Parameter Store paths; one log group; media `GetObject`/`PutObject` on the two upload prefixes; published bucket `PutObject`/`DeleteObject` under `published/` and `ListBucket` limited to that prefix; `cloudfront:CreateInvalidation` on one distribution; `execute-api:Invoke` on the 15 deployed routes of API `yjnjp1r95b` stage `dev` (identical to the preview branch's `preview-backend-invocation-policy.json` and to the deployed route table, all `AWS_IAM`). Only `ecr:GetAuthorizationToken` and `cloudwatch:GetMetricData` use `Resource: *` (not resource-scopable). The NAT role has Session Manager only.

Checks run: Access Analyzer `validate-policy` on the rendered policy: 0 findings. `simulate-custom-policy` with the live boundary: 38 of 38 expectations hold (allowed where intended; denied for image push, deletes elsewhere, listing media, reading the published bucket, the state bucket, other secrets, unlisted routes, other APIs, other distributions, creating or updating distributions, preview buckets, preview parameters and log groups).

## Admin monitoring of previews

The admin dashboard (Monitoring page) shows, for live projects: identity (name, portfolio), latest build state, timestamp, whether a working image exists, the preview service's safe failure reason, and the last hour of that project's container output (`GET /api/admin/monitoring/projects` and `.../{id}/logs`, `preview_diagnostics.py`). CloudWatch stays the source of truth; nothing is stored in PostgreSQL or S3.

- **Who:** the routes sit on the admin router (`require_admin`); a test proves owners and anonymous callers get 403/401 and that CloudWatch is not contacted before the check.
- **Which logs (verified against the real account):** the preview stack's groups are `/livefolio/dev/{control-api, deployment-worker, build-result, domain-lifecycle, ecs-task-state, runtime-reconciler, preview-builds, preview-tasks}` plus Container Insights. Only two are read: `preview-tasks` (streams `project/<projectId>/...`, so one project is queried by prefix) and `control-api`. Build logs (`preview-builds`) are not read: their streams are named by build ID, not project, so they cannot be limited to one project. The safe failure reason from the preview API covers build failures.
- **Boundary change (the one IAM change beyond the first plan):** every preview log group is tagged `Workstream=Previews`, so the boundary denied all access to them. The boundary gets a **read-only carve-out for exactly the configured groups** (`FilterLogEvents`, `GetLogEvents`, `DescribeLogStreams`): the tag and name denials are split so those actions on those two groups are not denied, while writes, deletes, tagging and every other preview resource stay denied. The backend role's identity policy then grants `logs:FilterLogEvents` on the same two groups only. `check_backend_plan.py` refuses any other boundary change. Simulation against the new boundary (15 cases): reads allowed on the two groups; denied for `preview-builds`, other control-plane groups, put/create/delete/retention/tag actions, preview parameters, repositories and buckets.
- **Limits:** window at most 180 minutes (default 60), 200 lines (default 100), 400 characters a line, 40,000 characters, 3 pages, 20 requests per minute per process.
- **Secrets in logs:** IAM cannot prevent a project from printing a secret. Lines are masked before leaving the API (private keys, AWS key IDs, JWTs, bearer tokens, URL credentials, `password/secret/token/key=...` values, long opaque strings). This is best effort and the page says so.
- **Hijazi's resources:** read-only use only; no change to his logging, state or stack.

## Security considerations

| Risk | Severity | Detail and mitigation |
| --- | --- | --- |
| **CloudFront to backend is HTTP** | Low to medium | By decision there is no origin TLS. With the VPC origin the hop runs inside AWS over CloudFront's managed interface in our private subnet, not over the Internet, but it is unencrypted. Upgrade path if required: Caddy or nginx with a certificate on the host (needs a domain). |
| **NAT instance is a single point of failure** | Medium (availability) | If it stops, the backend cannot reach Cognito keys, the preview API, ECR or SSM; the static portfolios and frontend keep working. Alarms notify only (automatic recovery is deferred by decision); recovery is a manual reboot or `terraform apply`. A second NAT or a managed NAT gateway ($33 a month) is the upgrade. |
| **NAT instance is software we patch** | Low | Image updates need a replacement (`user_data_replace_on_change`) or Session Manager. No inbound from the Internet; accepts only HTTPS from the backend security group; forwards only TCP 443 from the application subnets; IMDSv2. |
| **One database credential** | Medium | The generated master user runs migrations and serves requests. Follow-up: a limited runtime role. |
| **Prefix-list rule admits any CloudFront distribution** | Low | Port 8000 accepts the shared CloudFront prefix list, so another account's distribution could reach it if it knew the private address, which is not routable from outside the VPC origin. Tighten to the service-managed group `CloudFront-VPCOrigins-Service-SG` after the VPC origin exists (documented follow-up; it cannot be referenced before creation). |
| **Backend can replace and delete published files** | Low | Needed for publishing; limited to the published bucket under `published/`. A compromised backend could deface any portfolio, as it already could through the database. |
| **Media published by copy** | Low | A published portfolio's images and videos are public by URL; unpublishing deletes them. |
| **Secrets reach the container as environment variables** | Low | Visible to root on the host (Session Manager only). In memory, removed after start. |
| **No Content-Security-Policy, no WAF** | Low | Managed security headers only. |
| **Alarms notify nobody until `alarm_email` is set** | Operational | Set it and confirm the email. |

## Expected monthly cost (us-east-1, on demand)

Compute and storage prices read from the AWS Price List API on 2026-11-19 (t4g.nano $0.0042/h).

| Item | Basis | Per month |
| --- | --- | --- |
| Backend EC2 `t3.small` | $0.0208/h × 730 | $15.18 |
| Backend EBS 20 GiB gp3 | $0.08/GiB | $1.60 |
| **NAT instance `t4g.nano`** | $0.0042/h × 730 | **$3.07** |
| NAT EBS 8 GiB gp3 | $0.08/GiB | $0.64 |
| NAT public IPv4 (Elastic IP) | $0.005/h × 730 | $3.65 |
| RDS `db.t4g.micro` single-AZ + 20 GiB gp3 | $0.016/h; $0.115/GiB | $13.98 |
| Secrets Manager, ECR, logs | | about $1.50 |
| CloudWatch alarms | 12 × $0.10 (first 10 free) | $0.20 to $1.20 |
| CloudFront VPC origin, S3, SNS, CloudFront function | no extra charge; within allowances at low traffic | about $0 |
| **Total** | | **about $39 to $41** |

The backend no longer has a public address, which removes the $3.65 it would otherwise cost; the NAT instance adds about $7.36 in total, against about $36.5 for a managed NAT gateway before data. NAT data: traffic to AWS services in the same Region (S3, ECR) is not billed as Internet transfer; other outbound bytes (Cognito keys, the preview API, package updates) are small. Not included: data transfer out above the CloudFront 1 TB allowance, S3 storage for uploads and published media ($0.023/GiB), the unrelated `CreditActivityEC2`. The $180 credit (expires 2027-05-14) covers about four to five months. Cost levers: instance classes, Multi-AZ (doubles RDS), a second NAT.

## What the plan changes

**83 to add, 2 to change, 0 to destroy.**

- Change 1: `aws_cognito_user_pool_client.web`, only `callback_urls` and `logout_urls` (the four loopback URLs stay; the CloudFront address is added).
- Change 2: `aws_iam_policy.platform_boundary` (a new policy version): the read-only log carve-out described under "Admin monitoring of previews". Roles that carry it pick up the new default version.
- Unchanged: the VPC, all four existing subnets, the existing route tables, internet gateway, both security groups and their rules, the user pool, domain, branding and `admins` group (24 resources). The two security groups are not modified: the NAT group is new.
- New network resources: two subnets, one route table with one route (to the NAT instance), two associations, one security group with two rules, one Elastic IP. No resource touches the database route table or subnets.
- `check_backend_plan.py` enforces this (type allowlist, no deletes, only two attributes on Cognito, the route, the NAT, the VPC origin, buckets, roles, RDS and EC2 rules).

## Deployment sequence (each step needs approval)

1. Re-plan immediately before applying; compare with the approved plan; apply only the saved plan. RDS, the VPC origin and CloudFront take about 15 minutes. The host boots and waits for an image.
2. Verify infrastructure read-only: resources exist, the NAT forwards (the backend host appears in Systems Manager), RDS is private and encrypted, no drift.
3. `deploy-backend.ps1`: build, push, point the host at the image. It migrates the database and starts the container.
4. Smoke tests: `/health` on the host through Session Manager, then through CloudFront (this proves the VPC origin); `/api/ready` returns 200 (database connectivity), and `/api/session` without a token returns 401 JSON.
5. `deploy-frontend.ps1`, then a **real publish** with a test account: portfolio with one live project, watch progress, open `/p/<name>` (static `site.json` and media from CloudFront), publish again unchanged (no rebuild), rollback, unpublish, then launch a project through Hijazi's service.
6. Test sign-in with the CloudFront callback; give the distribution ARN to the preview workstream's protected inventory; set `alarm_email`.

Rollback: set `image-tag` to the previous tag (application); `terraform apply` of the previous commit (infrastructure); the database has deletion protection, a final snapshot and 7 days of point-in-time recovery.

## Verified so far

- Terraform format and validation; read-only plan against the real remote state (account `750544086628`, `us-east-1`).
- 127 platform tests (including the boundary carve-out rules and an all-HTTPS outbound check), 91 backend tests on PostgreSQL 17 (all-or-nothing publishing, concurrent workers, a crashed worker's lease, retries after S3/CDN errors, a preview-service outage, rollback, unpublish, admin diagnostics access, redaction and limits), 33 web tests (all pass).
- A real browser (Edge) end-to-end run against the real API and worker with a simulated preview service: create, edit, failed autosave recovery, **one Publish that builds, writes the static file and switches the version**, a secrets-only republish that does not rebuild, public page, launch, owner isolation, unpublish.
- The backend image from `apps/api` ran locally against PostgreSQL 17 with the host's hardening flags (earlier milestone).
- Not yet verified (needs apply): cloud-init and NAT forwarding on real instances, the CloudFront VPC origin to the backend port, RDS TLS from the host, S3 copy and CloudFront invalidation with real credentials, real sign-in on the CloudFront address, the worker against Hijazi's real build service.

## Blockers, decisions and cross-workstream changes

No blocker prevents applying the plan. To know before approving:

1. **Merged preview integration.** This branch contains Hijazi's integration branch (`HJ` at `3fd904b`, the code behind draft PR #98) merged locally so the publish worker builds on `preview_sync`, project secrets and migration `0006`. His branch, PR and AWS resources are untouched. When PR #98 lands, this PR shrinks to the platform and publishing work; the overlapping files are `project_builds.py`, `publication.py`, `main.py` and the Dockerfile.
2. **Changed contracts (need the owners' review under ARCHITECTURE.md section 0):** `POST /api/portfolio/publication` now returns 202 with a job (was 200, synchronous); `GET` adds `job` and `publishing`; the owner-facing Deploy button is removed (the `/deployment` endpoints remain for status and the admin pages); publishing now requires live projects to build successfully; migration `0007_publish_pipeline` adds `publish_jobs` and `publish_job_projects`; new variables in `.env.example`.
3. **Preview error events from `control-api`:** the group exists and is now readable, but its streams are empty, so it is unverified whether the preview service writes the structured `livefolio_preview_error` records the page filters for. Until it does, that source shows no events (not an error).
4. **Sign-in from deep links.** The redirect address is always the site root (registered); the admin page you came from is remembered in the browser and restored afterwards. Only known admin pages can be restored (`safeReturnPath`, tested against open-redirect forms). Nothing else in the application needs sign-in on a deep link.
5. **Domain.** The `cloudfront.net` address is used; a custom domain is a later decision (I04).
6. **CloudFront VPC origin on port 8000.** AWS documents EC2 instances in private subnets as VPC origins (private DNS name as the origin, an internet gateway on the VPC, the CloudFront origin-facing prefix list in the security group). None of that restricts the port, and the provider accepts 8000, but the documentation states no port range and the API reference page for the field could not be read, so the first apply is the real proof. Fallback: container on port 80 (`backend_port` plus the Dockerfile).
7. **`landing.test.js` (resolved, not a code defect):** it failed here with "Invalid hook call" only while a stale Vite dependency cache (`apps/web/node_modules/.vite`, git-ignored, left by earlier local dev-server and end-to-end runs) existed. A clean checkout of `main` passes; deleting the cache makes it pass on this branch too (33/33). It can reappear locally after the browser test; delete that folder.

## Deployment record (2026-11-19)

Applied to account `750544086628`, `us-east-1`. **Site: https://d3kyk9mq9d0ykr.cloudfront.net/** (distribution `E137TUVNZJTWDO`). `terraform plan` afterwards: no changes.

**Account plan constraints found at apply (the account is on the AWS free plan):** EC2 accepts only free-plan instance types and RDS allows at most 1 day of automated backups. Two settings therefore differ from the documented defaults, both in the git-ignored `terraform.tfvars`:

- `nat_instance_type = "t4g.micro"` (`t4g.nano` is rejected). About $3.06 a month more.
- `db_backup_retention_days = 1` (7 is rejected). Upgrading the account plan allows 7 days again; then set the variable back and apply (an in-place change).

Also found and fixed while deploying: an invalid character in a security group rule description; the RDS parameter group's `apply_method` (RDS reports `pending-reboot`); five backend modules missing from `.dockerignore`; and the PowerShell deploy scripts on Windows PowerShell 5.1 (native stderr treated as an error, ECR token too long for the Docker credential helper). `monitoring.py` used boto3 clients as context managers, which real boto3 does not allow; every admin monitoring call returned 500 until fixed (a cross-workstream fix to A27 code). `site.json` now sends `max-age=0, s-maxage=300` so browsers revalidate and unpublish or rollback show at once. NAT automatic recovery is deferred by decision: its two status alarms notify only.

**Verified against the real deployment** (real Cognito sign-in through the hosted UI, real API through CloudFront, real preview pipeline and Fargate):

- Sign-in as developer and administrator; anonymous and wrong-role requests refused.
- Private backend instance (no public IP) online in Systems Manager (NAT forwarding), pulled its image from ECR, reached RDS over TLS and ran the migrations; `/health` and `/api/session` through the CloudFront VPC origin on **port 8000** (no fallback needed).
- First publish with a project that cannot build: the whole publish failed, naming the project and the reason; the portfolio stayed unpublished and no `site.json` existed.
- Publish with a good project: built through Hijazi's pipeline into ECR, published as `published/<name>/site.json` on S3 behind CloudFront; the public page rendered it from the static file.
- Unchanged republish reused the image (no rebuild). Visitor launch started the prebuilt container on Fargate and served the app at the project's own CloudFront address.
- Update with a failing build: the publish failed and the previous version stayed live and unchanged. Fixed and republished; rollback restored the previous version within seconds; unpublish took the page offline (the app shows "unavailable").
- Monitoring: administrator metrics, platform and preview logs, project diagnostics from CloudWatch; a developer reads diagnostics of their own project only (another developer's project answers 404; admin routes answer 403 or 401).
- S3 buckets refuse direct access (403).

**Not exercised:** idle shutdown timing of a Fargate task (Hijazi's component), automatic NAT or host recovery, a real failure of the NAT instance.

**Cost with these settings:** about $42 to $44 a month (NAT $10.42: instance $6.13, disk $0.64, Elastic IP $3.65; backend instance and disk $16.78; RDS $13.98; alarms, logs, ECR, secrets about $2 to $3; CloudFront and S3 inside free allowances at low traffic). Test accounts used for the run were deleted; the test portfolios remain in the database.

## 2026-11-27 release note

Release `6d1f858` adds the owner dashboard, inline full-screen previews, and a one-time static portfolio refresh. The approved administrator is the Cognito subject configured as `COGNITO_ADMIN_SUBJECT`; both the `admins` group and that exact subject must match.

The `COGNITO_ADMIN_SUBJECT` SSM parameter was created through the AWS CLI before rolling the backend because this workstation could not reach the Terraform provider registry. It exists in AWS but is not yet in Terraform state. Before the next platform `terraform apply`, initialize Terraform with a verified provider, then import the parameter and review the plan:

```powershell
terraform import 'aws_ssm_parameter.backend_environment["COGNITO_ADMIN_SUBJECT"]' '/livefolio/dev/platform/backend/env/COGNITO_ADMIN_SUBJECT'
terraform plan
```

The release set the backend image tag through SSM and uploaded the frontend to the existing S3 bucket, followed by a CloudFront invalidation. No network or preview infrastructure resources were changed.
