# LiveFolio — Integration Contracts (Review Draft v1)

> **Status: REVIEW REQUIRED — NOT A FINALIZED API SPEC.** This file specifies what every team must exchange and which interfaces still require an explicit team decision. Read [ARCHITECTURE.md](ARCHITECTURE.md) before using it. Do not interpret an example as an authorized production endpoint.

## 0. Mandatory safety and change-control gate

**Sensitive or shared-interface changes require a second check from the other affected owner(s) BEFORE implementation or merge.** Notify Mohamad (PM), document the exact change and impact, and obtain explicit review from everyone whose code or AWS resources it affects. For any breaking architecture or cross-workstream contract change, **meet with the whole team** first.

**If a requirement, identifier, API field, default value, permission, network path, AWS service configuration, secret handling rule, or response format is undefined: STOP. Mark it `UNDEFINED` in the issue/PR, list options and affected parties, and discuss it with the relevant owners.** Coding agents must not quietly fill in gaps, fabricate resource IDs, change interfaces, reduce security, or assume an example is the contract. No production credential or real user secret may be placed in a GitHub issue, PR, code, fixture or documentation.

Sensitive topics needing explicit second review include: auth and admin access, secret access, IAM, public network/TLS/DNS, per-project isolation, persistent data migrations and rollback, SQS/API payloads, project image/version selection, Terraform, deployment authorization, destructive actions, monitoring access and AWS spend.

This draft intentionally distinguishes **approved behavior**, **proposed interface shape**, and **UNDEFINED — confirm before use**.

## 1. Interfaces and ownership

| Interface | Producer / owner | Consumer | Contract status |
| --- | --- | --- | --- |
| Static web build | HH, React/Vite | Dokmak's S3/CloudFront, Mohamad's CD | Build must be static; exact commands/path UNDEFINED |
| Backend Docker image / health | HH, Python FastAPI | Dokmak's EC2, Mohamad's CD | Dockerized backend approved; image/port/path UNDEFINED |
| PostgreSQL | HH defines schema; Dokmak provides RDS | FastAPI | PostgreSQL approved; exact schema/version/connection format UNDEFINED |
| Cognito config/tokens | Dokmak provisions Cognito | HH React and FastAPI | Cognito approved; exact User Pool/App Client/flow and role mapping UNDEFINED |
| Media upload | Dokmak provides S3/IAM | HH FastAPI + React | S3 private media approved; upload URL contract UNDEFINED |
| Preview control private HTTP API | Hijazi owns | HH FastAPI | Private HTTP + AWS IAM-based auth approved in principle; precise SigV4/API Gateway or equivalent design UNDEFINED |
| Async build and ECS lifecycle | Hijazi owns | Hijazi's internal consumers | SQS/CodeBuild/ECR/ECS approved; HH must not implement SQS consumers |
| Admin preview policy | SSM Parameter Store and approved backend access | HH admin API, Hijazi runtime | Global editable config approved; paths/payload/permissions UNDEFINED |
| Logs and status | Dokmak platform / Hijazi previews | HH FastAPI admin APIs | CloudWatch / EventBridge approved; exact query API UNDEFINED |
| CI / release | Mohamad | Team | Required tests; manual deployment trigger and approval during stage 1 |

**Backend is FastAPI, NOT Express.** Use Pydantic and OpenAPI for backend request/response validation; Zod applies to React client-side validation. Both sides should align on one documented API schema; Python code does not consume a TypeScript-only shared package directly.

## 2. Main application behavior contract (approved semantics)

- One developer account → at most one logical portfolio.
- New account → create portfolio; existing account → edit portfolio.
- Form changes update **draft** only. Autosave persists drafts; the public portfolio reads the **active published snapshot**.
- A portfolio has exactly **two published version slots** and one active slot pointer. Publish overwrites the **inactive** slot with a snapshot and makes it active; rollback switches active slot. A → B → rollback A → B' → rollback A → C → D leaves **D active and C in the other slot**. No unlimited history.
- Published snapshot includes project **display/presentation fields**. Running project image versions are managed independently, and portfolio rollback never triggers a Docker rebuild.
- Unique validated user-chosen subdomain; published public content may be read without login; unpublished/disabled portfolios are unavailable publicly.
- Live project deployment is only triggered by a **developer's explicit Deploy/Redeploy**, not on GitHub pushes, portfolio edits or visitor Launch. The GitHub commit SHA/image reference of a successful deployment must be retained; a failed redeploy preserves the previous working image.
- On published-portfolio visit, prewarm eligible deployed live projects according to central admin settings; duplicate visits must not spawn duplicate tasks. Visitor Launch uses already-built image, starts task if needed, and shows true readiness/error state.
- App launches within a **dedicated LiveFolio full-screen preview view** with collapsible minimal header.
- Project environment variables/secrets edits are staged; effective deployment changes only after explicit Redeploy. Secret-only redeploy does **not** require Docker image rebuild, but newly launched tasks use the approved new secret revision. Values are not returned after saving.
- Admins can view overview, users, deployments, containers, logs, settings, stop previews, retry failed builds, disable portfolios. Authorization is enforced server-side; audit important actions.
- Preview policy applies to already published portfolios on new activity without requiring republishing, with existing sessions not abruptly stopped solely by lowering a limit.

## 3. Portfolio data schema — contract owner HH

Approved *logical* elements (physical database design left to HH): Cognito subject / user identifier; user role; one portfolio owner; unique subdomain; selected template/customization; editor section content; editable draft; two snapshots and active pointer; regular/live projects with GitHub URL; successfully deployed image references/commits; deployment records.

Schema must enforce:
- Atomic publication/rollback and unambiguous active slot.
- Owner isolation and unique portfolio/subdomain constraints.
- Optional sections omitted from public rendering when empty.
- Portfolio rollback changes display metadata but not runtime image.
- Never store raw images, Docker images or project source code in PostgreSQL; store S3 keys, ECR refs and GitHub references instead.

**UNDEFINED, HH to propose and review:** exact table names/column types, section JSON keys, project validation and content fields, DB version, migration command, association between project records and version snapshot, concurrency locks, error response model and transaction semantics.

Cross-team review necessary for project/deployment identifiers used by Hijazi, migration commands for Mohamad, and DB connectivity requirements for Dokmak.

## 4. Application API contract — HH owner

The eventual documented API must specify for **each endpoint**: method/path, auth role, inputs and validation (Pydantic/OpenAPI), response example, standard errors, idempotency and tests. Minimum behaviors:

| Operation family | Required capabilities |
| --- | --- |
| Auth | Cognito signup/login/logout/reset integration and FastAPI token verification; developer vs admin |
| Portfolio | Get/create current account's portfolio; save/retrieve draft; publish, unpublish, rollback; reserve/check subdomain |
| Content/media | Add/edit/delete portfolio sections/projects; obtain scoped S3 presigned uploads |
| Projects | Mark live/regular; request Deploy/Redeploy; read deployment status; launch or obtain preview status |
| Admin | Users/portfolios, disable/restore; deployment inspect/retry; containers list/stop; logs/metrics; global settings |
| Public | Resolve published portfolio from host/subdomain; show active published snapshot only; visitor-triggered eligible prewarm |

**UNDEFINED — HH must write actual paths, bodies, status codes and error envelopes in OpenAPI before preview or frontend integration.** These are required behaviors, not fabricated route names. Explicitly refuse requests that bypass owner/admin checks. Browser must never receive AWS credentials.

## 5. Preview service contract — Hijazi ↔ HH

**Boundary:** FastAPI calls a **private authenticated HTTP preview service**. Hijazi alone owns SQS, CodeBuild, ECR, ECS, Fargate lifecycle, routing and preview-specific secrets integration. A GitHub merge is not an API contract; both sides must agree on the callable interface.

Minimum actions for Hijazi to specify and demonstrate:

| Action | Inputs that must be defined | Outputs that must be defined |
| --- | --- | --- |
| Deploy/redeploy | Authorized user/project identity; repo URL; Dockerfile/build config; desired explicit revision or latest-at-deploy | Job ID, accepted/duplicate outcome, build state |
| Deployment status | Project or job ID | State, timestamps, commit SHA, image ref on success, safe failure reason |
| Prewarm/start | Published portfolio/project IDs and applicable policy; duplicate-request key | Preview/session ID, starting/ready state |
| Preview readiness / route | Authorized project/session ID | Route or URL for the **in-site full-screen experience**, health/readiness, expiration |
| Stop | Authorized admin/project/session ID; reason | Stop acknowledgement and final status |
| Secret config/redeploy | Project-scoped names/revisions and role, **no secret values in logs** | Saved/staged revision and deploy status |
| Admin list / retry | Admin identity, filters, action intent | Actual task/build state, retry job ID, auditable result |

**UNDEFINED — Hijazi + HH must approve exact HTTP method, route, request/response schemas, timeout, retry/backoff, canonical IDs, idempotency key, pagination and errors.** The build endpoint must respond quickly with a job ID; long CodeBuild operations occur asynchronously in Hijazi's internal SQS workflow. HH polls status or uses an explicitly approved notification mechanism. No synchronous waiting for build completion.

### Service-to-service authentication

Approved principle: AWS IAM-based service identity, **not hardcoded API keys**. **UNDEFINED:** exact implementation (e.g., IAM-authorized API Gateway/SigV4 or another AWS-supported mechanism), authorization mapping, network path and role policy. Dokmak + Hijazi + HH must review and prove actual local-dev and EC2 access before use. A private HTTP API is **not** secured merely by having an obscure URL.

### Preview HTTP delivery to visitors

Public preview application traffic must reach the right ECS container securely while remaining inside LiveFolio's dedicated full-screen UI. The preview backend may use internal routes/hosts, but these are not user-promoted independent project deployments. **UNDEFINED:** TLS termination, iframe/embedding strategy, cookie/WebSocket behavior, hostname/path scheme and session authentication. Hijazi and HH must agree and test two distinct project deployments; do not assume arbitrary applications always permit embedding.

## 6. Runtime, SQS and project secrets — Hijazi owner

- Only **public GitHub repositories containing Dockerfiles** supported on Saturday. Repo changes alone do not trigger rebuilds.
- CodeBuild builds requested revision; immutable image version in ECR. Failed redeploy leaves previous successfully deployed image usable.
- SQS messages have unique job IDs, bounded retry with DLQ and duplicate-message safeguards.
- ECS tasks scoped to one project, minimal task permissions and bounded CPU/memory/runtime.
- Prewarming: enabled/disabled; all/first N/on-demand; max per-portfolio concurrency; idle timeout; maximum runtime. Effective global policy in **SSM Parameter Store**, not per-portfolio published snapshots.
- Track visitor activity enough to implement **idle-based** shutdown, plus hard maximum duration. Limit bot-triggered prewarming and duplicate starts.
- Project secrets stored under project-scoped AWS Secrets Manager access. API only reveals names/status, never saved values, including to ordinary app admins. Privileged AWS IAM actors can potentially read values; restrict and audit access. Secret edits are staged until Redeploy. Do not log plaintext; changing secret alone need not rebuild image.

**UNDEFINED:** SQS queue schemas, CodeBuild source/role, exact allowed project ports, image retention policy, preview maximums/cost cap, activity detection mechanism, SSM key paths, secrets version-pinning mechanics, and precise handling of currently running tasks during redeploy. Hijazi decides preview internals, but anything HH consumes requires both teams' signoff.

## 7. Dokmak's AWS platform delivery contract

Dokmak provides:
- EC2 Docker host for main FastAPI backend; deployable image start command/port and health checking agreed with HH/Mohamad.
- RDS PostgreSQL with private networking, secure credentials, migration access.
- Cognito User Pool + public browser app client; explicit admin privilege provisioning and token validation details.
- Private S3 media bucket and authorized upload mechanism; frontend static bucket + CloudFront; wildcard user-subdomain DNS, route for main API and HTTPS via ACM/Route 53.
- Shared VPC/network/DNS outputs used by Hijazi; separate Terraform state from Hijazi's preview resources.
- IAM roles allowing only necessary app AWS operations, authorized CloudWatch/SSM access and secret retrieval for platform credential injection.

**Deliver to developers, via approved secure/config channels:**
- AWS account/region, DNS/certificate/CloudFront outputs; Cognito User Pool and App Client IDs and allowed origins; API base host; backend image start/port/health expectations; PostgreSQL connection mechanism; S3 bucket logical names and upload rules; IAM role names/ARNs, relevant Terraform outputs.
- A **configuration-name manifest**, approved by HH and Mohamad, and a sanitized `.env.example`. No actual production passwords, secret values or permanent keys in docs/issues.

**UNDEFINED:** exact environment-variable names, hostnames, chosen AWS region, instance type, Python startup command/port, DB connection secret path, origins/CORS, terraform output names and deploy SSH/SSM method. These must be agreed before automation, not guessed.

## 8. Configuration / environment parity

HH must implement one codebase for local and AWS environments: switch configuration, credentials and adapters only.

| Concern | Local | AWS |
| --- | --- | --- |
| Web | Vite dev server | Static S3/CloudFront build |
| FastAPI | Docker Compose | Docker on EC2 (pulled image) |
| PostgreSQL | Local Docker database | RDS PostgreSQL |
| Cognito | Actual development pool/client | Provisioned Cognito pool/client |
| Media | Approved development S3 bucket or contract-equivalent adapter | AWS S3 with IAM |
| Preview | Mock implementation of **same** contract until Hijazi endpoint exists | IAM-authenticated private HTTP service |
| Monitoring/settings | Mock or authorized development adapter | CloudWatch and SSM via FastAPI |

Do not put real AWS keys in the browser, GitHub Actions logs, .env.example or fixtures. Exact config keys and release commands must be signed off by HH, Dokmak and Mohamad.

## 9. CI, tests, operations and change review

- PRs: mandatory lint/format/type/unit/integration/contract/build checks applicable to touched code. **No bypass for small UI changes.**
- Stage 1: merge to `main` **does not deploy**. Mohamad manually triggers a deployment and grants approval.
- Stage 2 (later): merge may trigger a deployment workflow, still subject to Mohamad approval.
- AWS deploy: build frontend/static assets and FastAPI Docker image; release database migrations in controlled order; validate health and run smoke checks. Failed release investigated/rolled back.
- Terraform PRs: fmt/validate/plan automatic; applying changes requires review and manual approval; separate platform and preview state.
- Cross-team acceptance: two separate users/portfolios; real published subdomains; on-demand deployed Docker image from public GitHub; actual running Fargate app in collapsible-header preview; timeout/prewarm settings; admin stop/log/retry/disable; secrets isolation; version rollback; required CI failure test.

### Before marking these files accepted

Each owner should check the relevant sections, convert remaining `UNDEFINED` interface details to concrete documented values, update fixtures/OpenAPI/examples, and approve the PR. A change request must state **decision, rationale, impact, reviewer(s) and test evidence**. When in doubt: stop and discuss.
