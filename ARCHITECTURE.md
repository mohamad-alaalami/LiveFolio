# LiveFolio — Architecture Agreement (Review Draft v1)

> **Status: REVIEW REQUIRED — not frozen.** This document captures decisions made by the team in planning conversations. It is not permission to assume undefined implementation details. Pair with [CONTRACTS.md](CONTRACTS.md) and the GitHub issue assigned to your task.

## 0. Critical rule: sensitive changes and missing decisions

**STOP, flag, and obtain a second check from the affected teammate(s) before making a sensitive or cross-workstream change.** This applies to coding agents and humans. Do **not** implement a plausible guess, silently change a contract, or bypass an issue because the code compiles.

Sensitive areas include:
- Authentication, authorization, Cognito groups, tokens, admin privileges, user isolation.
- Secrets and credentials, IAM roles, infrastructure access, network exposure, TLS, DNS and routing, S3 permissions.
- PostgreSQL schema/migrations affecting persisted data; draft/publish/rollback semantics; deployment/image selection; destructive operations.
- SQS payloads, backend↔preview APIs, callback/status contracts, Terraform outputs or shared infrastructure.
- GitHub Actions permissions, deploy/approval workflow, production configuration, AWS costs, concurrency and lifecycle limits.

**Process:** (1) identify the issue and exact proposed change, (2) state impacted files/APIs/resources and risks, (3) notify Mohamad (PM) and all affected owners, (4) obtain explicit second review/approval **before** implementation or merge, and (5) update both documentation and tests as necessary. For architecture or cross-workstream contract changes, **hold a short meeting with all five team members** before adopting the change. No unilateral modifications.

**If anything required is undefined, ambiguous, inconsistent, or technically impossible, say `UNDEFINED` in the issue/PR and ask the relevant people.** Never invent an AWS resource, URL, API shape, authorization mode, secret policy, or default. A task blocked by missing decisions remains blocked until owners resolve them.

Suggested escalation ownership:
- Application UX, schema and app API: Hasan Haidar + Mohamad Malek Hoteit (HH is the active application implementer today).
- Main platform AWS, DNS, VPC, RDS, Cognito, S3: Hasan Dokmak.
- Preview service, Docker builds, ECR, ECS, SQS, project secrets/runtime: Hasan Hijazi.
- GitHub workflow, quality gates, release coordination: Mohamad Al Aalami.
- Any interface crossing these responsibilities: **both relevant owners + Mohamad**. Breaking architectural change: **full team meeting**.

## 1. Product and delivery scope

LiveFolio builds one developer portfolio per registered account. It is a portfolio website, not a CV/PDF generator; the editor experience resembles FlowCV. First-time users create their portfolio, returning users edit it. Public landing page requires no login; editing and publishing do. Saturday scope includes full admin functionality; **AI video, AI helper, CV import, multilingual UI, highly flexible templates, and bring-your-own frontend files are future/optional work, not committed Saturday tasks.**

Developer-facing behavior:
- Landing page; Cognito signup/login/logout/reset; create/edit experience rather than a conventional dashboard.
- Left-hand vertical content editor and large live reactive preview on the right.
- At least **one complete fixed template**; another if time permits. Sections include personal profile, about, education, experience, projects, skills, links and basic template selection. Exact form fields and UI layout remain HH's implementation choices unless they alter shared data contracts.
- Regular projects include display data and GitHub links; live projects additionally have explicit deploy/redeploy and required Dockerfile repository inputs.
- Autosave edits to **draft**; **Publish/Publish Changes** alone updates public content. Unique validated user-selected subdomain `username.livefolio.com`; unpublish supported.
- Portfolio versioning: one draft and **exactly two published slots**, one active. Publish overwrites inactive slot, makes that slot active; rollback switches active slots. Example: A → B → rollback A → B' → rollback A → C → D leaves **D active, C other**, no A/B/B' history.
- Published snapshots include project *presentation* data; rollback does not implicitly rebuild or roll back the project's deployed Docker image.

Admin panel (mandatory): overview, users/portfolios (including disabling a portfolio), deployments/retries, running containers/manual stop, monitoring/logs, global preview configuration. Admin operations must be authorized on the server and auditable.

## 2. Technology and topology

- **Frontend:** React + TypeScript + Vite, producing static assets for private Amazon S3 + CloudFront.
- **Backend:** **Python + FastAPI** in a Docker image on Amazon EC2. Earlier Express/Node recommendations are **superseded**. Backend data validation uses Pydantic; frontend may use Zod for client-side validation.
- **Database:** PostgreSQL, developed locally; Amazon RDS PostgreSQL in AWS. Application uses the same code across environments, changing config/credentials and adapter selection, not rewriting business logic.
- **Auth:** Amazon Cognito; developers by default, administrators manually granted. Exact token flow and Cognito group claim rules need formal contract agreement before wiring security-sensitive behavior.
- **Media:** Amazon S3; only keys/references in PostgreSQL. Source repositories stay on GitHub; Docker images in ECR.
- **Live project build:** On developer's explicit Deploy/Redeploy, Hijazi uses SQS + AWS CodeBuild → ECR; no automatic rebuild on GitHub pushes and no build when visitors Launch. An unsuccessful new build must leave the previously working image available.
- **Preview runtime:** ECS Fargate isolated per application/task with project-scoped credentials, HTTPS routing, CloudWatch/EventBridge status and automatic shutdown.
- **Preview UI:** Visitor enters a dedicated full-screen preview view within the LiveFolio experience with a minimal **collapsible header** (back, project, LiveFolio branding, true status); actual app occupies most of the screen.
- **Prewarming:** A visit to a published portfolio can start eligible deployed live projects in advance. Admin-configured enabled/mode (all/first N/on-demand), per-portfolio concurrency, idle timeout and maximum runtime; enforce deduplication, bot/rate protections and sensible global cost protection. Admin policy updates affect **existing published portfolios without republishing**; existing active sessions should not be abruptly terminated just because a limit was lowered.
- **Global runtime configuration:** AWS Systems Manager Parameter Store; secrets in AWS Secrets Manager. Project secret changes are staged until explicit Redeploy; secret-only redeploy need not rebuild the image. Existing running deployments do not silently receive changed secrets.
- **Observability:** CloudWatch Logs/Metrics, CloudWatch alarms where justified; EventBridge for ECS lifecycle events; CloudTrail for auditing privileged AWS access as supported.

AWS-facing services may need IAM/networking integrations not fully designed here: see CONTRACTS.md. Do not claim a chosen implementation exists before provisioning/tests.

## 3. Ownership: one owner per infrastructure surface

| Area | Accountable owner | Scope |
| --- | --- | --- |
| Main product app | Hasan Haidar + Mohamad Malek Hoteit jointly | Frontend, FastAPI, database schema/migrations, app-level security/UI, admin APIs. They determine their internal task split; HH is implementing the application today. |
| Main AWS platform | Hasan Dokmak | Shared VPC/networking/DNS, EC2/Docker hosting, RDS, Cognito provision, S3/CloudFront, platform IAM/secrets/monitoring and infrastructure outputs. |
| Live preview system | Hasan Hijazi | Public-repo Docker build, CodeBuild, ECR, ECS/Fargate, SQS consumers, preview HTTP API, preview-specific routing, prewarming/shutdown, per-project Secrets Manager integration and runtime logs. |
| CI/CD and PM | Mohamad Al Aalami | GitHub Actions, quality gates, release approval, deployments, coordination, cross-team integration/QA. |

Dokmak owns **shared VPC/DNS**, Hijazi owns **preview-specific** resources; maintain **separate Terraform configurations and state**. Agree shared identifiers and permission boundaries before modifying resources. Never allow two agents to own the same resource.

### Main platform and preview system boundary

React talks to FastAPI. FastAPI talks to PostgreSQL, Cognito token verification, S3 and authorized monitoring/configuration integrations. **FastAPI communicates with Hijazi's preview system through an authenticated, private HTTP API.** Hijazi owns internal SQS messages, CodeBuild, ECR/ECS and runtime implementation. **Do not make HH implement SQS consumers or ECS orchestration.** The exact private API and identity mechanism need agreement in CONTRACTS.md.

## 4. Local development → AWS

Use a **single codebase**. Develop React/Vite locally; run FastAPI + PostgreSQL with Docker Compose locally; integrate with a real development Cognito configuration and S3 where needed; use a mock implementing the identical preview API until Hijazi's real service is available.

Runtime configuration is supplied via named environment variables and approved secrets injection. Never commit .env values, access keys, passwords or real project secrets.

Early integration goal: get a minimal frontend, Dockerized FastAPI backend and database access working on AWS before the full app is finished.

Deployment targets:
- React static build → S3 + CloudFront; wildcard `*.livefolio.com` maps portfolio hosts, without per-user manual DNS creation.
- Backend Docker image → ECR (main-platform image repository) → EC2 pulls/runs image; approved release replaces container automatically; health check and rollback on failure.
- Local PostgreSQL connection → RDS connection in AWS; run controlled versioned migrations.
- Project previews remain on **separate Fargate tasks**, never run in the main EC2 backend container.

Current actual AWS domain ownership, endpoints, regions, VPC IDs and account permissions are not supplied here; they must be verified by Dokmak, not guessed.

## 5. Repository and development practices

Planned monorepo layout (adapt only after team review):
```
apps/web/                 # React/Vite frontend
apps/api/                 # Python FastAPI backend
packages/shared/          # frontend schemas/contracts; no assumption that Python imports TS
infrastructure/platform/  # Dokmak
infrastructure/previews/  # Hijazi
.github/workflows/        # Mohamad
compose.yaml              # local web/backend/database as agreed
ARCHITECTURE.md
CONTRACTS.md
```

**npm workspaces apply to JS/TS packages; they do not manage Python dependencies.** Python dependency/version management and the final local Compose command need to be specified and reviewed before scaffolding. React TypeScript may use Zod; FastAPI uses Pydantic and a compatible OpenAPI contract to avoid drifting schemas. ESLint/Prettier for TS; Python lint/test tooling is still to be finalized and shared with CI.

All PRs require automated checks and passing tests, with no casual exceptions. **Initially merging to main and deploying to AWS are separate actions.** Mohamad manually triggers a deployment and approves it. Later, merges may trigger a deployment workflow **subject to Mohamad's approval**. Terraform PRs run format/validate/plan; apply requires explicit review/approval. Every deployment runs smoke tests; failures require investigation or rollback. GitHub Actions should use narrow AWS roles/OIDC, not long-lived keys.

## 6. Open technical decisions — raise, do not silently resolve

The team has approved the architecture principles, **not** every implementation detail. The following need owner review in CONTRACTS.md before dependent code:
- Python package manager/version, React build commands and exact Docker build/start/health contract.
- PostgreSQL schema, migrations, atomic two-slot algorithm, RDS versions and backup details (HH/Dokmak).
- Cognito login flow, admin group/claim mapping, token audiences and local callback URLs (HH/Dokmak).
- Exact API paths/payloads and cross-service identity (HH/Hijazi/Dokmak).
- Exact SQS message format, preview port/interface/routing and TLS/iframe/cookie compatibility (Hijazi + HH where public UI depends).
- Deployment state machine, source revision pinning, secret revision semantics and runtime activity detection (Hijazi/HH).
- Environment-variable names, Terraform outputs, AWS region/account, private networking and DNS zone configuration (Dokmak/Hijazi/Mohamad).
- Cost ceilings, log retention, project resource caps and data retention (owners + Mohamad).

**These open items must be actively surfaced and agreed upon before their dependent tasks; they are not an invitation for an agent to choose independently.**

## 7. References and acceptance

Primary tracking: [LiveFolio GitHub Issues](https://github.com/mohamad-alaalami/LiveFolio/issues). Particularly P03 (#3), P04 (#4), P05 (#5), P06 (#6), P07 (#7), P08 (#8), A01 (#13), I01 (#42), J13 (#66), C07 (#73).

This draft becomes binding only after the affected team members have reviewed it, answered outstanding questions, and approved the architecture change-control policy. Any approved update should record **date, decision, rationale, impacted components and reviewers** in its PR description.
