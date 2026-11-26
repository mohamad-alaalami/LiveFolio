# LiveFolio

**Automated Generation and Deployment of Standalone Developer Portfolios with Live Project Previews**

LiveFolio is a cloud-based platform that automatically generates and deploys developer portfolios from profile information, GitHub repositories, and Docker configurations. Beyond displaying project descriptions and screenshots, LiveFolio aims to let visitors launch and interact with previously undeployed full-stack applications directly from a developer's portfolio.

The project is being developed as part of **CMPS 297U — Cloud Computing** at the American University of Beirut (AUB), Fall 2026.

## Table of Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [Architecture](#architecture)
- [Technology Stack](#technology-stack)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
- [Security and Reliability](#security-and-reliability)
- [Team](#team)
- [Project Status](#project-status)

## Overview

Traditional developer portfolios often rely on screenshots, descriptions, and links to source code. Visitors may not be able to try an application without setting it up locally, while developers must separately manage hosting and deployment.

LiveFolio aims to simplify this process by automating portfolio generation, website deployment, and on-demand application previews through shared AWS infrastructure.

Each generated portfolio will have its own publicly accessible HTTPS URL. Project previews will run on shared compute resources with isolation and lifecycle controls.

## Key Features

Planned capabilities include:

- **Portfolio generation:** Create developer websites from profile information, education, experience, skills, and projects.
- **GitHub integration:** Retrieve project source code from GitHub repositories.
- **Docker integration:** Build and run supported containerized applications.
- **Automated deployment:** Generate and publish standalone portfolio websites.
- **Unique public URLs:** Provide a distinct HTTPS address for each portfolio.
- **Interactive project previews:** Allow visitors to launch and interact with supported applications on demand.
- **Deployment status:** Track progress, readiness, and failures.
- **Automatic cleanup:** Stop inactive previews and release compute resources.
- **Multi-tenant security:** Separate application configurations, permissions, and runtime environments.

## Architecture

The proposed architecture separates portfolio hosting from application preview execution.

### Portfolio generation workflow

1. A user submits profile information, a GitHub repository, Docker configuration, and required application settings.
2. An API validates and registers the generation request.
3. An asynchronous workflow queues and processes deployment jobs.
4. Application images are built and stored in a container registry where required.
5. The generated portfolio is published as a standalone website.
6. Visitors access the portfolio through its unique public URL and can request supported project previews.

### Proposed AWS services

| Component | Proposed technology | Responsibility |
|---|---|---|
| API layer | Amazon API Gateway and AWS Lambda | Request handling and validation |
| Job processing | Amazon SQS and deployment workers | Asynchronous generation and controlled concurrency |
| Static hosting | Amazon S3 and CloudFront | Portfolio website storage and delivery |
| DNS and routing | Amazon Route 53 | Portfolio subdomains and routing |
| Container registry | Amazon ECR | Storage of built application images |
| Preview runtime | Amazon ECS on EC2 or AWS Fargate | On-demand application execution |
| Metadata | Amazon DynamoDB | Job and deployment state |
| Secrets and permissions | AWS Secrets Manager and IAM | Secure configuration and access control |
| Monitoring | Amazon CloudWatch | Logs, metrics, and operational visibility |
| Infrastructure | Terraform | Reproducible infrastructure provisioning |

The final service configuration and deployment workflow will be determined during implementation.

## Technology Stack

- **Cloud provider:** Amazon Web Services (AWS)
- **Infrastructure as Code:** Terraform
- **Application packaging:** Docker and supported Docker Compose configurations
- **Container registry:** Amazon ECR
- **Container execution:** Amazon ECS on EC2 or AWS Fargate
- **Static website hosting:** Amazon S3 and CloudFront
- **Asynchronous processing:** Amazon SQS and deployment workers
- **Monitoring:** Amazon CloudWatch

The application framework, programming languages, database implementation, and CI/CD tooling will be documented as they are finalized.

## Project Structure

```text
apps/web/            React frontend and Vite build
apps/api/            FastAPI app, Dockerfile, and API tests
packages/contracts/  Shared web/API contract fixtures
Makefile             Setup, development, build, and test commands
```

## Getting Started

The A01 draft uses Node.js 22.12+ (LTS), npm, Python 3.12, and Make.
Docker is required for the container path. Local setup requires no cloud
credentials.

From the repository root:

```sh
make setup
```

Run `make dev-api` and `make dev-web` in separate terminals. Open
[the web app](http://127.0.0.1:5173). The public landing page can be browsed without signing in or starting the API.
Vite proxies direct requests to `/health` to the API on port 8000.

```sh
make test
make build
```

The build writes `apps/web/dist/`. To check the built files locally, keep the
API running and use `npm run preview --workspace @livefolio/web`. The preview
server is available at `http://127.0.0.1:4173` and uses the same local API proxy.

To run the API in Docker, stop the local API to free port 8000 and run:

```sh
make docker-build
make docker-run
```

From another terminal, `curl -fsS http://127.0.0.1:8000/health` should return
`{"status":"ok"}`. The web app works against either API runtime.

### Local PostgreSQL

A02 adds the user, portfolio, project, and deployment tables. Use a local
PostgreSQL 17 server and create an empty database, then point the migration at
it. Run the following from the repository root after `make setup`.

```sh
export DATABASE_URL='postgresql://YOUR_LOCAL_USER@127.0.0.1:5432/livefolio_dev'
make db-migrate
```

Use a separate test database. The tests create and remove a temporary schema
inside that database, so the test user needs permission to create schemas.

```sh
export TEST_DATABASE_URL='postgresql://YOUR_LOCAL_USER@127.0.0.1:5432/livefolio_test'
make test-db
```

The same migration can run as an explicit release step using the approved
database connection. From the built API image, the migration command is
`python -m alembic upgrade head`. The API does not run migrations on startup.

### API authorization (A03)

Protected routes can use the FastAPI `authenticated_identity` or
`require_admin` dependency. The portfolio owner check looks up the verified
Cognito identity in PostgreSQL. Pass the returned owner ID into owner-scoped
database operations. Admin access uses a separate dependency.

The local configuration names proposed for the team to review are
`COGNITO_ISSUER`, `COGNITO_CLIENT_ID`, and `COGNITO_ADMIN_GROUP`.
Set all three together using the approved Cognito configuration. A03 uses
signed Cognito access tokens and denies protected requests when the verifier
is unconfigured. The public health endpoint remains available.

Missing or invalid credentials return 401. A signed-in developer attempting
an admin action receives 403. An owner-only lookup returns 404 for both missing
and inaccessible portfolios. Errors use an object with `error.code` and
`error.message`. The exact group mapping, token audience or scope requirements,
and error format need review before client integration. The verifier caches
the signing keys for five minutes. A newly rotated key can be rejected until
the cache expires.

### Cognito account screens (A05)

This local implementation proposes Cognito managed login with the authorization
code flow and PKCE. Set these public Vite values when Dokmak supplies the
development app client from I08:

- `VITE_COGNITO_DOMAIN` is the HTTPS origin of the managed login domain.
- `VITE_COGNITO_CLIENT_ID` is the public app client ID. A browser client uses
  no client secret.

Enable the code grant and `openid` scope. In Cognito, allow the exact frontend
landing URL as both callback and sign-out URL. Use the frontend origin's root
URL with a trailing slash and an AWS-supported local callback host. Restart
Vite or rebuild static files after changing the values. Start the FastAPI server
with the A03 issuer, client ID, and admin group settings for the same pool.
Vite proxies `/api/session` locally. The production frontend origin must route
`/api/session` to the backend with the Authorization header forwarded and
caching disabled. Confirm this route with Dokmak before release.

The hosted screens process passwords and confirmation codes. The browser
keeps the verified session for the current tab in `sessionStorage`, so a page
reload keeps the user signed in and on the same page (the editor section is in
the URL as `?section=`). The session is cleared on logout, on expiration, or
when the tab closes, is never shared with other tabs, and a restored session
is re-checked with `/api/session` before it is used. The backend verifies the token before returning
the session role. With the development pool configured, verify signup, email
confirmation, login, wrong password, reset, logout, and developer/admin roles
with test accounts. Local automated tests use simulated Cognito responses.

### A01 draft interfaces

| Item | Proposed value |
| --- | --- |
| Static web artifact | `apps/web/dist/` |
| API Docker build context | `apps/api/` |
| Container HTTP port | `8000` |
| Public health probe | `GET /health` with HTTP 200 and `{"status":"ok"}` |

The health probe is public and returns a constant liveness result. Login and
protected routes belong to A03. The portfolio API and deployment interfaces
remain subject to P05 and P07. The browser uses a relative health URL through
the local proxy. Production routing is part of the platform deployment
contract. A static build can be hosted independently of the API, and the same
API image can run locally or on a managed container runtime.

## Security and Reliability

Security and reliability are core design considerations.

The project aims to:

- Apply least-privilege IAM permissions.
- Keep secrets out of source code and public repositories.
- Isolate application workloads and tenant-specific configuration.
- Restrict supported container configurations and resource consumption.
- Track deployment failures and implement safe retries and cleanup.
- Keep published portfolio websites available when a project preview fails.
- Limit concurrent previews and shut down inactive environments.
- Monitor infrastructure usage and estimate AWS operating costs.

## Team

Developed by students at the **American University of Beirut (AUB)** for CMPS 297U — Cloud Computing.

| Team member | Primary responsibility |
|---|---|
| Mohamad Al Aalami | Project management, security, and reliability |
| Hasan Dokmak | AWS infrastructure and DevOps |
| Hasan Hijazi | Application packaging and live runtime |
| Hasan Haidar | Full-stack platform development and deployment automation |
| Mohamad Malek Hoteit | Full-stack platform development and deployment automation |

## Project Status

**Status: Initial development and architecture planning.**

The project is intended to culminate in an AWS-hosted demonstration featuring at least two independently generated portfolios, each with a unique public URL and an interactive, previously undeployed full-stack application.

Planned validation includes:

- End-to-end portfolio generation and deployment.
- Interactive preview startup and routing.
- Availability of static portfolios when previews fail.
- Concurrent deployment request handling.
- Tenant configuration separation.
- Automatic shutdown of idle previews.
- Reproducible infrastructure provisioning with Terraform.
- Basic AWS cost estimation.

As implementation progresses, this README will be updated with the actual architecture, setup instructions, supported application configurations, and deployment procedures.

### Portfolio entry after sign-in (A06, issue #18)

FastAPI uses the verified Cognito issuer and subject to find the signed-in
user's portfolio in PostgreSQL. `GET /api/portfolio` returns the owner's
portfolio ID and subdomain, or null for a new account. `POST /api/portfolio`
takes a subdomain and creates an empty draft, or returns the account's existing
portfolio. The edit entry is where A07 will attach the editor.

**AWS handoff for Dokmak.** Use the same migrated schema on private RDS
PostgreSQL and inject `DATABASE_URL` into FastAPI through the approved
configuration mechanism. Route `/api/portfolio` to FastAPI on the same
origin as the signed-in app, forward Authorization, allow GET and POST, and
disable CloudFront caching on this path. Supply reserved platform labels in
`RESERVED_PORTFOLIO_SUBDOMAINS` as a comma-separated list before enabling
portfolio address claims. A06 saves the address label only. Wildcard routing
and static publishing are handled by their own tasks. Review the proposed API
shape and reserved labels with the platform team before deployment.

### Portfolio editor workspace (A07, issue #19)

Signed-in users open the workspace after FastAPI returns their portfolio.
A07 uses the authenticated A06 portfolio lookup and the existing AWS routing
for `/api/portfolio`. The preview renders in the browser as part of the
static frontend build. Profile and About edits update this preview in memory.
Draft persistence and public publishing use later app workflows.

### Personal details editor (A08, issue #20)

Profile, About, and Links keep draft edits in memory and preview valid changes.
Portraits use a temporary browser URL. For AWS integration, Dokmak and the app
team will need to agree on the private S3 media bucket, the upload policy, and
how FastAPI issues owner-scoped upload and read access. Save the S3 object key
with the draft after upload. Apply file size and type checks on the server as
well. The temporary browser URL is only for the editor preview.

### Education, experience, and skills (A09, issue #21)

These sections save ordered lists in the owner's PostgreSQL draft. Use
`GET /api/portfolio/records` to load them and `PATCH /api/portfolio/records`
with `section` and `entries` to save one list. The proposed P05 draft keys
are `education`, `experience`, and `skills`. Saving leaves the published
versions alone.

For Dokmak, route this path to FastAPI with Authorization forwarded, GET and
PATCH allowed, and caching disabled. It uses the existing private RDS
connection and schema.

### Projects editor (A10, issue #22)

Both project types support a description and repository link. Regular projects
can optionally upload an MP4 or WebM demo video up to 500 MB (500,000,000
bytes) from the project form. Live projects save the GitHub repository and
Dockerfile settings and can be launched by visitors.
FastAPI validates the shape of these settings. Repository access, Dockerfile
existence, and image builds belong to the private preview service. Editing a
project does not launch a build or change the current deployment reference.
Removing a project hides it from the editor and retains its ID for published
snapshots and deployment history.

For Dokmak, run the project editor migration with the existing RDS migration
step. Forward Authorization and allow GET, POST, PUT, and DELETE on
`/api/portfolio/projects` and its child paths with CloudFront caching disabled.
Set `PROJECT_VIDEO_BUCKET` to the approved private S3 bucket and configure
the API instance role for PutObject and GetObject on `project-videos/*`.
For local development, set `PROJECT_VIDEO_DIR` to a writable private directory
instead. The browser sends the selected file to the authenticated API, which
enforces the size limit and checks the file header. FastAPI spools uploads to
a temporary file before transferring them to private S3. For Dokmak, allow
500 MB request bodies on the video route and size temporary disk space and
proxy timeouts for concurrent uploads. Playback uses an expiring
S3 URL or local file response after an ownership check. Existing public
snapshots may keep references to old objects, so replacement and removal do
not immediately delete stored objects. Public playback belongs to publishing.
Deploy/Redeploy requires the agreed IAM connection to Hijazi's service.

### Portrait and legacy project image storage (A11, issue #23)

Upload a portrait in Profile. Project image upload and display have been removed
from the current editor and template; existing image API routes and stored
objects remain for compatibility with older published data.
FastAPI checks ownership, limits the upload to 5 MiB, and verifies JPEG, PNG,
or WebP image contents. The draft stores an object key. Local tests use
`PORTFOLIO_MEDIA_DIR` with a private writable directory.

For Dokmak, set `PORTFOLIO_MEDIA_BUCKET` to the approved private S3 bucket.
Give the FastAPI IAM role PutObject and GetObject on `portfolio-images/*`.
Route the portrait and project image API paths to FastAPI with Authorization
forwarded, GET/PUT/DELETE enabled, and caching disabled. Reads issue a short-lived
S3 URL after the owner check. Allow the S3 image origin in the frontend CSP
if the deployment uses one. The API handles the upload body, so the browser
needs neither S3 write permission nor AWS credentials. Review the API-mediated
upload shape with Dokmak under I07 before AWS rollout. Publishing will handle
public image delivery. Keep objects referenced by existing snapshots when
planning cleanup.

### Portfolio template (A12, issue #24)

The editor renders `PortfolioTemplate` using its shared `PortfolioContent`
type. The template shows populated sections and hides empty ones. The editor
resolves private portrait and project media through the signed-in API. For
future public publishing, pass the active snapshot's display data and
published media URLs to the same template. The template does not need AWS
credentials, draft API calls, or preview runtime access.

### Instant portfolio preview (A13, issue #25)

The template uses the current editor values for personal details, records,
and project presentation. Typing, moving entries, and changing project text
only update the browser preview. Explicit save actions still write to the
private draft, and publishing remains a separate action. No AWS configuration
changes are needed for this task.

### Draft autosave (A14, issue #26)

Valid changes to personal details, education, experience, and skills save to
the private draft after a short pause. The editor reloads saved values and
offers a retry when a save fails. Project forms keep their explicit Save
project action so adding or editing a project never queues a deployment.
Draft writes affect neither published slot.

For Dokmak, forward GET and PATCH on `/api/portfolio/draft/personal` and
`/api/portfolio/records` to FastAPI with Authorization forwarded and caching
disabled. Autosave uses the existing RDS PostgreSQL connection and needs no
migration or new AWS resource.

### Platform admin dashboard (A22, issue #34)

Sign in via Cognito with an account Dokmak has already added to the configured
`COGNITO_ADMIN_GROUP` (currently `admins`). The same sign-in flow works from
the **Admin sign-in** link or a direct link to `/admin`. Use **My portfolio** to
return to the regular editor. The admin navigation links to Overview, Users,
Deployments, Containers, Monitoring, and Settings. FastAPI checks the signed group claim on every
`/api/admin/*` request. Developers are refused even if they open a direct link.

For Dokmak, serve the same static entry point at `/admin` and `/admin/*` on the
main site without redirecting the browser to `/`. Cognito still uses the root
URL for callback and logout. After sign-in, the app restores the requested admin
page. Keep the `/api/admin/*` behavior pointed at FastAPI.

The overview reads counts, portfolios, projects, and deployment records from
PostgreSQL. Preview settings, status and explicit admin Stop use the private
HJ preview API. The optional adapter expects `PREVIEW_API_BASE_URL` and
`PREVIEW_API_REGION` for the IAM-enabled API Gateway once agreed with Dokmak.
Grant the EC2 role execute-api:Invoke only for the approved routes. Forward
Authorization for /api/admin/* to FastAPI and disable caching. Admin operations
return an unavailable error until the upstream is configured. This dashboard
does not expose owner activity statistics. Runtime settings are stored by
Hijazi's service. Deploying this branch does not provision AWS resources.

### Publishing a portfolio (A15, issue #27)

The editor publishes a snapshot of saved presentation data to the existing
PostgreSQL slots. Unpublish hides the active snapshot and keeps the draft and
reserved label. Publication never queues a project build. Locally, the static
app displays public portfolios at `/p/<label>`.

For Dokmak (I04), the proposed deployment uses the existing static CloudFront
app shell. Set `VITE_PORTFOLIO_DOMAIN` to the approved wildcard suffix when
available, and serve index.html for the portfolio host's root and for direct
`/p/<label>` links. Route `/api/public/portfolios/*` and the owner-only
`/api/portfolio/publication` to FastAPI with caching disabled. Forward
Authorization on owner requests. The media routes authorize from the active
published snapshot before redirecting to short-lived S3 reads. Public data
comes from RDS and the frontend remains a static build. Review this delivery
with I04 before enabling wildcard DNS.

### Two-version rollback (A16, issue #28)

Once both published slots are filled, the editor shows **Rollback**.
The owner-only `POST /api/portfolio/publication/rollback` switches the
active published slot in PostgreSQL. Draft edits stay available to publish
later. Unpublished portfolios must be published again before rollback is
available. The public portfolio reads the newly active snapshot.

For Dokmak, route the rollback path to FastAPI with Authorization forwarded
and caching disabled. It uses the existing PostgreSQL schema and does not
call the preview runtime.

### Public portfolio routing (A17, issue #29)

The static app uses the hostname's one-label prefix under
`VITE_PORTFOLIO_DOMAIN` to select a public portfolio. It uses the active
published snapshot from FastAPI and renders it with the A12 template.
Visitors need no Cognito session. The apex host still serves the main app.
For local hostname testing, build with `VITE_PORTFOLIO_DOMAIN=localhost`,
start the Vite preview server, and open `http://<label>.localhost:4173/`
for an existing published label. Without a configured suffix, use
`/p/<label>`.

For Dokmak, I04 supplies the HTTPS wildcard and routes the public API to
FastAPI. Keep the public snapshot and media API responses uncached so
unpublish and rollback take effect on the next request.

### Live project builds (A18, issue #30)

Owners can select Deploy or Redeploy after saving a live project. The editor
polls the platform API while a build is queued or running. FastAPI forwards
explicit requests to Hijazi's `POST /v1/deployments` and checks status with
`GET /v1/deployments/{jobId}`. Retries reuse the saved request ID and payload.
Only an IMAGE_READY result with artifact details changes the project's current
image. GitHub pushes and visitor Launch do not start builds. Publishing queues
an asynchronous build for every changed live project. Repeated publishing with
unchanged settings does not create duplicate builds. The owner can view build
status in the publication details card; the admin activation policy controls when ready images
start as containers after a visitor opens the public portfolio.

For Dokmak, apply migration `0003_project_build_jobs` before starting the API.
The existing IAM preview adapter uses `PREVIEW_API_BASE_URL` and
`PREVIEW_API_REGION`. After the connection is approved, grant the platform role
access to the two deployment routes and forward Authorization on the platform
route `/api/portfolio/projects/{projectId}/deployment` with caching disabled.
No platform AWS resources are created by this branch. This is the explicit
single-project build flow. The publication route also queues live project builds
for the durable preview reconciler; staged secret changes and project domain
readiness use separate integration contracts.

### Live project variables (A19, issue #31)

Selecting **Live** while creating a project shows one **Add environment variable**
button below the GitHub repository URL. Every value, including `NODE_ENV`,
`DATABASE_URL`, and API keys, goes through the IAM-protected preview API into a
project-scoped AWS Secrets Manager secret. The platform stores names and a
version reference only. `GET /api/portfolio/projects/{projectId}/environment`
returns saved names, never protected values. Re-enter existing protected values
when replacing the complete set. Saving a new project stages its entered values
before Deploy. Explicit Deploy or Redeploy activates the staged version;
configuration-only Redeploy reuses the image.

The older `/variables` route remains for compatibility with already stored
plain settings. The unified environment editor reads those legacy values for
their owner and removes them from PostgreSQL only after the complete set has
been accepted by Secrets Manager. New values use `/environment` exclusively.
Forward Cognito Authorization and disable caching for both methods on that
route. Apply migration
`0006_preview_sync`, configure the preview API endpoint and region, and grant
the platform role access to the secrets, redeploy, retention, and retirement
routes before enabling `PREVIEW_SYNC_ENABLED=true`. Without that connection,
saving environment values returns 503 and leaves entries in the browser for retry.

### Public live project launch (A20, issue #32)

A visible published portfolio requests a visitor session when it has eligible
live projects. FastAPI selects projects in snapshot display order. It requires a
successful image and checks domain readiness with Hijazi's preview service.
The service applies the current prewarm policy and owns container reuse. The
CV keeps its Projects section near the top, with a link from each live project
to a separate Live demos section below the CV. That lower section repeats each
project's title and description above its build status and embedded preview.
With the default
`PREWARM_ALL` policy, ready projects open automatically up to the portfolio's
configured concurrent container limit. Other policies show a button to open
eligible projects. Heartbeats only renew a viewing session.
Older snapshots need to be republished once to record which projects were
published as live. A draft removal keeps the project launchable while it still
belongs to the active published snapshot.

For Dokmak and Hijazi, the existing platform SigV4 adapter needs the private
visit, start, status and heartbeat routes plus read-only
`GET /v1/project-domains/{projectId}` to skip domains that are still provisioning.
Keep the public `/api/public/portfolios/*/preview/*` routes uncached and apply
edge throttling to visit and launch before enabling public previews. Serve the portfolio over HTTPS
and allow `https://*.cloudfront.net` in its iframe policy. The project must
allow the portfolio origin to embed it. No AWS resources are provisioned here.

### In-page project preview (A21, issue #33)

Each live project renders in its own sandboxed iframe in the Live demos section
of the public portfolio page. Its status bar offers **Hide preview**;
the visitor can reopen it with **Show live project**. If startup fails, the
inline panel shows the failure and offers a retry. Each simultaneously viewed
project has its own visitor session and heartbeat.

The view uses the A20 routes. Live verification depends on J09 HTTPS delivery
for two isolated projects, including their embedding headers, cookies and
WebSocket traffic.

### Admin overview (A23, issue #35)

`GET /api/admin/overview/summary` reads LiveFolio users, publicly visible
portfolios, recorded build failures, and the ten latest deployment records
from PostgreSQL. It also checks Hijazi's existing read-only project and build
status routes to count running previews and include failures that FastAPI has
yet to record. A preview counts as running after the ECS RUNNING event moves
it to health checking or ready. Recent activity shows deployment submissions.

The temporary adapter checks at most 12 projects and 12 pending builds per
refresh. If a complete count cannot be verified, the corresponding card shows
**Unavailable** while PostgreSQL-backed data stays visible. Replace the bounded
reads when J10 supplies bulk status. Dokmak can use the existing uncached admin
API routing and IAM-signed GET permissions for `/v1/previews/{projectId}` and
`/v1/deployments/{jobId}`. No new AWS resources are required.

### Admin users and portfolios (A24, issue #36)

The **Users** page searches platform user IDs and portfolio subdomains. Filter
by portfolio status and use the listed URL to inspect a portfolio. The user
list reads PostgreSQL and includes platform users without a portfolio. It
does not query the Cognito user pool directly.

`GET /api/admin/users` lists and filters users.
`PUT /api/admin/portfolios/{portfolioId}/visibility` accepts a boolean
`disabled` field. Disabling hides only that portfolio from public routes.
Restoring makes its active published version visible again if the owner still
has it published. Each change writes the admin identity, portfolio, action,
and time to PostgreSQL in the same transaction. Repeating the same request
does not duplicate the audit event.

For Dokmak, apply migration `0004_portfolio_audit` to the platform PostgreSQL
database before deploying. The existing uncached admin and public API routing
covers these endpoints. No preview service or IAM changes are required.

### Admin deployments (A25, issue #37)

The **Deployments** page lists build attempts newest first. It refreshes known
pending jobs using Hijazi's build status endpoint and identifies entries
whose live status is unavailable. Open a deployment to see the last recorded
state and any safe failure reason supplied by the preview service.

The admin-only retry action creates a linked attempt from the latest failed
build of a live project. It reuses the failed build's saved configuration,
including its repository revision field. A branch reference can resolve to a
new commit. A repeated request resumes the same retry if submission did not
finish. The old build stays in history, the retry records the admin identity,
and a failed retry preserves the current image.

For Dokmak, apply PostgreSQL migration `0005_deployment_retry` before deployment.
Use the existing uncached admin API routing and private IAM-signed
`GET /v1/deployments/{jobId}` and `POST /v1/deployments` operations. No new AWS
resources or preview routes are needed. Live end-to-end verification depends
on J05.

### Admin live containers (A26, issue #38)

The Containers page checks up to 12 deployed live projects per page against
Hijazi's private preview status API. It shows active task-backed previews,
their owner, project, readiness and time elapsed since the preview start
reported by the service. Empty pages can occur when projects are stopped.
A status lookup failure shows an error and a retry button.

The admin Stop request includes the preview session displayed on the page.
FastAPI serializes Stop against platform visit and Launch requests and refuses
a session that has been replaced. It sends a stop for the selected project
and writes the admin, target and request result to application logs.
The existing private stop operation is project-scoped. J08 must enforce a
session check at the preview service for protection from changes outside
the platform lock. J10 should provide the bulk ECS-backed inventory and
authoritative task timing. Both integrations require live AWS verification.

For Dokmak, use the existing uncached admin API routing and approved IAM
permissions for `GET /v1/previews/{projectId}` and `POST /v1/previews/stop`.
Keep admin logs in the approved operational log destination.

### Admin monitoring and logs (A27, issue #39)

The **Monitoring** page reads the latest available EC2 CPU and instance
status checks, plus ECS Container Insights CPU, memory, and task count.
Each reading shows its CloudWatch timestamp. The error list shows up to
25 matching events from the last hour, including the request ID, route
template when available, and CloudWatch stream. Match the request ID to the
`X-Request-ID` response header. Raw log messages and request data are excluded.

For Dokmak, configure `MONITORING_AWS_REGION`, `MONITORING_EC2_INSTANCE_ID`,
and `MONITORING_PLATFORM_LOG_GROUP` using the I10 deployment outputs. Ship
FastAPI's error output to the platform operations log group, preserving each
JSON error record. Keep `/api/admin/monitoring/*` uncached and forward
Authorization. Preserve `X-Request-ID` on error responses.

For Hijazi, use the cluster name from J10 for
`MONITORING_PREVIEW_CLUSTER_NAME`. Configure
`MONITORING_PREVIEW_OPERATIONS_LOG_GROUP` for an approved operations log
group once it emits structured error records. The reader expects
`level: ERROR`, `event: livefolio_preview_error`, a UUID `requestId`, and an
HTTP 5xx numeric `status`. An optional `route` is a route template.
Keep user-container stdout out of this group. The preview log feed still
needs J10 to supply these events.

Use the platform's AWS role for `cloudwatch:GetMetricData` and
`logs:FilterLogEvents` scoped to the approved log groups where supported.
No AWS resources are provisioned and no database migration is required.
Live verification requires I10/J10 configuration and IAM review.

### Admin preview settings (A28, issue #40)

Open **Admin → Settings** to load the global preview policy. Admins can
choose display-order prewarm, first N, launch on demand, or disabled. For
first N, the service starts at most the smaller of N and the per-portfolio
soft limit. Admins can also change the idle timeout from five to ten minutes.
New visits read the saved policy without republishing portfolios.

FastAPI validates and forwards settings to Hijazi's existing
`GET/PUT /v1/runtime-policy` API over the IAM-signed connection. Hijazi's
service persists the policy in its existing SSM Parameter Store entry.
For Dokmak, confirm the approved admin invocation permissions and keep
`/api/admin/runtime-policy` uncached. No new AWS resources or migration are
required.

Hard maximum runtime still needs a J12 policy field and enforcement in
the preview reconciler. The page shows it as pending and sends only fields
that the current preview service supports. Live SSM verification depends on
the I11/J12 deployment.

### Application integration test (A29, issue #41)

The application-checks workflow runs `npm run test:e2e` with Chromium and a
disposable PostgreSQL database. Locally, run `make setup`, install Chromium
with `npx --no-install playwright-core install chromium`, set
`TEST_DATABASE_URL` to a test database, and run `npm run test:e2e`.
You can set `E2E_CHROMIUM_PATH` to use an installed Chrome or Chromium binary.

The test builds the static frontend and starts FastAPI with a temporary
database schema. It covers sign-in, creation, draft validation and save retry,
deploying a project, publishing, owner access checks, launching in the public
portfolio, and unpublishing. It uses signed test tokens and simulated Cognito
and preview responses. Live AWS verification still requires the deployed
Cognito, private preview API, and CloudFront preview delivery.

### Owner activity dashboard

`/dashboard` shows the signed-in owner their published portfolio views and
accepted live preview launch requests. Admin accounts retain `/admin` for
platform infrastructure and can open their own portfolio activity separately.
The public page records a view after its snapshot loads by calling
`POST /api/public/portfolios/{subdomain}/views` with a page-scoped UUID.
Retries with that UUID are idempotent. Refreshing the page records a new view.
An accepted `POST .../preview/projects/{projectId}/launch` records one launch
per request ID; failed or pending requests are excluded. The protected
`GET /api/portfolio/dashboard` reads counts scoped to the authenticated owner.
These are page views, not unique visitors, and do not include database or
third-party API requests made inside a project. No IP addresses are stored.
Apply platform migration `0008_owner_activity` after `0007_publish_pipeline`
before serving these endpoints. Public POST abuse can inflate the counts;
edge rate limiting is needed if the figures will be used for billing or
security decisions.
