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

## Runtime ownership

Hasan Hijazi owns preview-specific SQS, CodeBuild, ECR, ECS/Fargate, runtime
secrets integration, lifecycle events, logs, prewarming, start/stop, and idle
cleanup. Hasan Dokmak owns shared VPC, DNS, and platform infrastructure. Their
Terraform configurations and state remain separate.

## Required reviews before AWS implementation

The team must approve the private HTTP API, IAM authentication design,
canonical identifiers, status enum, SQS payload, shared Terraform outputs,
region/networking, routing/TLS, resource limits, activity detection, secret
revision behavior, and cost ceilings.
