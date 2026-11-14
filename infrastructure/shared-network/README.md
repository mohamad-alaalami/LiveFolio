# Shared AWS network foundation

> Review required. This configuration was added on `HJ` after the team reported
> that the originally assigned shared-network work had not started. Do not apply
> until Dokmak and Mohamad review the ownership change, CIDRs, cost, DNS and plan.

This separate Terraform state creates:

- one `us-east-1` VPC across two availability zones;
- two public subnets for the shared ALB and public-IP Fargate tasks;
- two isolated private subnets reserved for RDS;
- an Internet Gateway and public route, with **no NAT Gateway**;
- one shared Application Load Balancer restricted to CloudFront origin traffic;
- a preview-task security group accepting traffic only from the ALB;
- ten pre-created CloudFront HTTPS preview slots using AWS-generated domains;
- an HTTP ALB origin with a default 404 and per-slot header routing.

The absence of NAT is intentional for the course cost profile. Fargate preview
tasks receive public IPs but have no direct inbound Internet rule. The isolated
RDS subnets have no Internet route.

```powershell
terraform init -backend=false
terraform fmt -check
terraform validate
terraform plan -var-file=terraform.tfvars
```

No purchased domain, Route 53 hosted zone, or ACM certificate is required for
the course deployment. Each iframe receives a distinct `*.cloudfront.net`
hostname. Buying a domain later only changes the public aliases, not the
container scheduler.
