# Preview Runtime Proposal

> **Status: review required.** This branch provides concrete code for team
> review. It must not be merged or applied to AWS until the affected owners and
> Mohamad approve the shared contract as required by `ARCHITECTURE.md` and
> `CONTRACTS.md`.

## Project model

- One portfolio may contain multiple independent projects.
- One project has one public GitHub repository.
- One project has one Dockerfile and one application container.
- LiveFolio collects deployment configuration in the UI and sends JSON.
- Repositories do not require a LiveFolio YAML or JSON file.
- Multi-container repositories are not supported.

```text
Portfolio
  Project A -> repository A -> ECR image A -> ECS task A
  Project B -> repository B -> ECR image B -> ECS task B
```

Projects build, start, stop, fail, and expire independently. A failed project
must not make its portfolio or another project unavailable.

## Proposed deployment request

The review fixture and machine-readable schema are:

- `packages/runtime-contract/test/fixtures/valid-request.json`
- `contracts/preview-deployment-request.schema.json`

The platform owns `portfolioId` and `projectId`. This proposal includes a
caller-generated `requestId` for idempotency. Ownership and exact formats of
all identifiers still require Hasan Haidar, Malek, and Mohamad's approval.

Normal environment-variable values may appear in the request. Secret values
must not. `secretNames` refers to project-scoped values handled separately
through Secrets Manager. Exact secret revision behavior remains under review.

## External project databases

LiveFolio does not provision, clone, reset, monitor, size, or clean project
databases. A developer whose application needs a database must create and
maintain a separate demo database or sandbox service and provide its required
configuration as environment variables and secret values.

Visitors use the demo application normally, including read/write operations
permitted by the application and database policies. The developer is
responsible for demo data, access rules, quotas, storage growth, provider
charges, resets, cleanup, email/payment sandbox configuration, and ensuring
that production data and credentials are never supplied.

LiveFolio stores submitted secret values in project-scoped AWS Secrets Manager
entries and injects them only into the runtime container. Secret values must
not enter Git, deployment JSON, SQS messages, logs, status responses, or the
browser. Browser-safe publishable keys may be ordinary environment values;
administrative or database secret keys remain server-side.

## Runtime ownership

Hasan Hijazi owns preview-specific SQS, CodeBuild, ECR, ECS/Fargate, runtime
secrets integration, lifecycle events, logs, prewarming, start/stop, and idle
cleanup. Hasan Dokmak owns shared VPC, DNS, and platform infrastructure. Their
Terraform configurations and state remain separate.

## Product domains and analytics boundary

- `livefolio.com` hosts the authenticated creator experience: portfolio editor,
  deployments, project controls, owner settings, and per-project analytics.
- `livefolio.com/admin` hosts authorized LiveFolio administrator controls.
- `<username>.livefolio.com` hosts only the public portfolio and its in-page,
  full-screen project preview experience.

Launching a project must not redirect the address bar to a separate public
project website. The portfolio frontend switches to an in-page preview view
with a collapsible LiveFolio header while internal routing sends application
traffic to the correct task.

Owner HTTP activity statistics are returned only through an authenticated
platform API after verifying portfolio ownership. Public portfolio pages never
expose owner analytics, logs, deployment controls, environment configuration,
secrets, or internal AWS identifiers.

Automatically collected request statistics are labeled as HTTP application
activity (`GET`, `POST`, `PUT`, `PATCH`, and `DELETE` with response classes),
not exact database operations. Direct browser-to-third-party traffic that does
not pass through LiveFolio is outside these statistics.

The LiveFolio administrator dashboard does not expose per-project HTTP method,
form, or database-interaction analytics. It is operational and shows only what
the platform team needs to run the service: active/starting/stopped tasks,
build and deployment states, CPU and memory usage, runtime duration, queue and
concurrency utilization, health-check and container failures, log access,
estimated AWS cost, policy configuration, retries, and authorized stop or
emergency-stop actions.

## Required reviews before AWS implementation

The team must approve the private HTTP API, IAM authentication design,
canonical identifiers, status enum, SQS payload, shared Terraform outputs,
region/networking, routing/TLS, resource limits, activity detection, secret
revision behavior, and cost ceilings.
