# Platform outputs and integration with the preview system

> **Status: review required.** Describes the architecture decided on 2026-11-14: two independent VPCs. Nothing described here is applied yet.

## Two independent VPCs

| | Platform VPC | Preview VPC |
| --- | --- | --- |
| Owner | Hasan Dokmak (`infrastructure/platform/`) | Hasan Hijazi (`infrastructure/previews/`) |
| CIDR | `10.40.0.0/16` | `10.50.0.0/16` |
| Holds | Backend EC2, PostgreSQL RDS | Preview ALB, ECS Fargate tasks |
| Created by | Platform stack: VPC, subnets, Internet Gateway, routes, platform security groups | Preview stack: its own VPC, subnets, Internet Gateway, routes, ALB and security groups |

There is **no VPC peering, Transit Gateway, VPN or shared subnet** between them, and neither stack reads or writes the other's Terraform state. The CIDRs do not overlap, so connecting them later remains possible. The platform's plan checker refuses any resource that would connect them.

Nothing in the application needs private connectivity. The backend's outbound calls are S3, Cognito's signing keys, the preview API and (privately, inside its own VPC) PostgreSQL. Nothing in the preview system calls the backend, and previews do not use the platform database.

## Platform network outputs

Consumed by this stack's own EC2 and RDS resources, and by operators. The preview stack does not use them.

| Output | Type | Meaning |
| --- | --- | --- |
| `vpc_id` | string | The platform VPC, `10.40.0.0/16` |
| `public_subnet_ids` | list(string) | Two public subnets in two Availability Zones (`10.40.0.0/24`, `10.40.1.0/24`), with Internet Gateway routes and automatic public IPs |
| `private_subnet_ids` | list(string) | Two isolated private subnets (`10.40.10.0/24`, `10.40.11.0/24`) with no route to the Internet. Used by RDS |
| `vpc_cidr_block`, `availability_zones` | string, list(string) | Descriptive |
| `backend_security_group_id`, `database_security_group_id` | string | Security groups for the backend host and the database |

## How the backend reaches the preview system

Over HTTPS to the preview control API (API Gateway, IAM authorization). The backend signs each request (SigV4, service `execute-api`) with the credentials of its EC2 instance role, as `apps/api/admin.py` and `apps/api/project_builds.py` do today. The backend host's security group already allows outbound HTTPS.

What the platform needs from the preview stack, delivered through its documentation or pull request and not through Terraform state:

- `PREVIEW_API_BASE_URL` (HTTPS) and the region;
- the API ID, stage and exact route ARNs the backend is allowed to invoke;
- the HTTP routes and their contract.

What the preview stack needs from the platform: nothing at the network level. If the team later chooses role assumption instead of a direct invoke policy, the platform's role ARN is predictable from its naming convention (`livefolio-<environment>-platform-<component>`).

The permissions-boundary question is covered in `proposals/preview-api-invoke-exception.md`.

## Rules for the platform VPC

- Platform security groups never accept traffic from a CIDR range of the VPC: the database accepts the backend group only, and the backend accepts CloudFront only.
- The VPC's default security group has no rules. Every workload must use an explicit security group of its own.
- There is no NAT gateway. Anything that needs the Internet runs in a public subnet with a public IP, which costs $0.005 an hour per address.
- Do not add a route or attachment toward `10.50.0.0/16` without a new team decision.

## Still open

- **UNDEFINED:** where the preview control service runs and what its API Gateway looks like. Until it exists the backend's preview features answer 503. Approver: Hasan Hijazi.
- **UNDEFINED:** state location and key for the preview stack. It has no backend block yet.
- Edge and DNS: no custom domain is owned, so the platform uses CloudFront default domains.
