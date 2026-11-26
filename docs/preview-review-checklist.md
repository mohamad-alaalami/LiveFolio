# Preview Contract Review Checklist

## Hasan Haidar and Mohamad Malek Hoteit

- [ ] Approve or edit the JSON Schema and valid request fixture.
- [ ] Confirm identifier ownership and formats.
- [ ] Define matching Pydantic/OpenAPI models.
- [ ] Approve private preview API operations, responses, errors, and timeouts.
- [ ] Approve the deployment status enum and frontend behavior.
- [ ] Approve non-secret environment and project-secret handling.
- [ ] Expose a developer acknowledgement that databases must be separate demo/sandbox resources and may receive visitor writes.

## Hasan Dokmak

- [ ] Confirm AWS account and region.
- [ ] Confirm VPC, subnet, egress, DNS, certificate, and routing boundaries.
- [ ] Approve the IAM-based FastAPI-to-preview authentication design.
- [ ] Define reviewed Terraform outputs consumed by `infrastructure/previews/`.
- [ ] Confirm ownership of any shared load balancer or API Gateway resources.

## Mohamad Al Aalami

- [ ] Approve build/runtime/concurrency/cost limits and retention periods.
- [ ] Approve required CI checks and manual Terraform apply/deployment gates.
- [ ] Review security, audit, emergency-stop, and failure-recovery behavior.
- [ ] Record reviewers and approved decisions in the PR/contract documentation.

## Hasan Hijazi

- [x] Provide a concrete single-container JSON contract proposal and validator.
- [x] Reject non-GitHub URLs, repository path escape, malformed JSON, and secret overlap.
- [x] Provide a Dockerized FastAPI preview-service draft with idempotent deploy and start/stop operations.
- [x] Keep database providers outside LiveFolio; accept only generic environment configuration and secret references.
- [x] Implement CodeBuild/ECR using the approved public-repository, single-container contract and initial limits.
- [x] Implement the reviewed SQS-to-Lambda-to-CodeBuild worker with five-attempt DLQ handling.
- [x] Implement EventBridge build-result handling for immutable image and commit metadata.
- [ ] Implement ECS/routing only after shared networking and routing are approved.
- [ ] Implement the private HTTP API only after its contract and IAM design are approved.
