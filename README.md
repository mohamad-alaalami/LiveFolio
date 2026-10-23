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

The repository structure will evolve as the implementation takes shape. A possible organization is:

```text
livefolio/
├── frontend/          # User interface and dashboard
├── backend/           # APIs and application logic
├── workers/           # Asynchronous deployment jobs
├── infrastructure/    # Terraform and AWS resources
├── tests/             # Automated tests
├── docs/              # Architecture and project documentation
├── .gitignore
└── README.md
```

This is a proposed structure, not a description of files already implemented.

## Getting Started

LiveFolio is under development. Setup instructions will be added once the application stack and local development workflow are established.

The eventual setup guide will cover:

1. Required tools and dependencies.
2. Environment variable configuration.
3. Local development and testing.
4. AWS credentials and infrastructure configuration.
5. Deployment and verification.

**Security note:** Never commit AWS credentials, API tokens, passwords, private keys, or real application secrets to this repository.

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
