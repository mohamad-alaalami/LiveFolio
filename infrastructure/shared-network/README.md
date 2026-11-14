# Shared AWS network foundation

> Review required. This configuration was added on `HJ` after the team reported
> that the originally assigned shared-network work had not started. Do not apply
> until Dokmak and Mohamad review the ownership change, CIDRs, cost, DNS and plan.

This separate Terraform state creates:

- one `us-east-1` VPC across two availability zones;
- two public subnets for the shared ALB and public-IP Fargate tasks;
- two isolated private subnets reserved for RDS;
- an Internet Gateway and public route, with **no NAT Gateway**;
- one shared Application Load Balancer;
- a preview-task security group accepting traffic only from the ALB;
- HTTP with a default 404, plus HTTPS/HTTP redirect when a reviewed ACM
  certificate ARN is provided.

The absence of NAT is intentional for the course cost profile. Fargate preview
tasks receive public IPs but have no direct inbound Internet rule. The isolated
RDS subnets have no Internet route.

```powershell
terraform init -backend=false
terraform fmt -check
terraform validate
terraform plan -var-file=terraform.tfvars
```

State backend, Route 53 records, ACM certificate creation/validation and the
final domain remain review-gated because account/domain identifiers are not yet
available.
