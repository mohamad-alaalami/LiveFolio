# Preview cost model — 2026-11-15

Region us-east-1, USD before tax. These are planning rates, not an enforced cap
or a statement of credit eligibility. Platform EC2/RDS and the existing root EC2
are outside this preview estimate. The team's combined $69/month figure needs
reconciliation with DK's actual inventory.

Assume 730 hours/month, one two-AZ ALB, ten projects with secrets, 5 GB tagged
images, 1 GB ordinary logs, 100 build minutes, 100,000 control calls, and light
preview traffic. Calculate gross charges first; account free allowances and
eligible credits may reduce the bill, but are shared with the platform.

| Item | Monthly model |
| --- | --- |
| ALB | $0.0225/hour × 730 = $16.43, plus $0.008/LCU-hour |
| ALB public IPv4 | Two addresses × $0.005/hour × 730 = $7.30; scaling can add addresses |
| Fargate + task IPv4 | $0.25×0.04048 + 0.5×0.004445 + 0.005 = **$0.0173425/task-hour** |
| Secrets | $0.40/project-month × ten = $4; API calls additional |
| ECR | $0.10/GB-month × 5 = $0.50; retained tagged images now grow with usage |
| CodeBuild | 100 general1.small minutes × $0.005 = $0.50 before free allowance |
| API Gateway HTTP | 100,000 × $1/million = $0.10 before allowance |
| Lambda | Allow roughly $0.50-$1 for light API traffic and scheduled workers before free allowances; duration/retries affect this |
| DynamoDB | Budget $0.10-$0.50 at small state volume, including lease writes and scans; PITR/storage additional |
| SQS | $0.40/million standard requests before allowance; batch polling/deletes count |
| CloudFront | No fixed hourly fee for standard pay-as-you-go distributions; account-aggregate request/transfer allowances may cover light usage |
| Ordinary logs | About $0.50/GB ingested, plus retention/query |
| Capacity monitoring | One custom metric and standard alarm, roughly $0.40/month before allowances |
| Container Insights | Enabled in the actual stack; custom metrics and performance logs are additional, not free. Reserve $2-$10 initially and measure actual dimensions/hours |
| S3 state/SSM/EventBridge | Small usage-dependent charges/allowances; no NAT or paid VPC endpoints |

Expected light-use baseline including ten secrets and an initial monitoring
reserve: approximately **$32-$42/month plus active task-hours and traffic**.
This supersedes the earlier $26-$33 estimate, which omitted a sufficient
Container Insights reserve. The reserve is uncertainty, not a price guarantee:
CloudWatch metric dimensions, performance-log volume, retries, and account free
allowances must be checked after an approved deployment.

A ten-minute task is about $0.00289 including its public IPv4. The proxy shares
that task's CPU/memory allocation; it does not require another Fargate task or
ALB. At 730 hours, one continuously running task adds $12.66/month; five add
$63.30/month. Increase CPU/memory using the same formula when applications need
more resources. Concurrent visitors to the same project share its task rather
than allocating one per visitor. Soft M can overflow for active projects, so it
is not a hard cost cap.

The lifecycle and runtime schedules each run about 43,800 times/month. Leases
add two writes per acquired operation. Domain polling is bounded to twenty
records/run, with at most two creations; scans and accumulated job history
remain a scaling cost. Secrets grow with project count ($0.40 each/month), even
when containers are off. Active tagged images are never expired by a global
five-image policy; storage growth is explicit rather than breaking restarts.

The second VPC adds no fixed VPC fee. No budget or billing setting was changed.
AWS Budgets alerts are not a hard spending limit. Credits reduce only eligible
charges; expiry, exclusions and account eligibility govern out-of-pocket costs.

Pricing references reviewed:

- https://aws.amazon.com/elasticloadbalancing/pricing/
- https://aws.amazon.com/vpc/pricing/
- https://aws.amazon.com/fargate/pricing/
- https://aws.amazon.com/secrets-manager/pricing/
- https://aws.amazon.com/codebuild/pricing/
- https://aws.amazon.com/ecr/pricing/
- https://aws.amazon.com/api-gateway/pricing/
- https://aws.amazon.com/lambda/pricing/
- https://aws.amazon.com/cloudfront/pricing/
- https://aws.amazon.com/cloudwatch/pricing/
- https://aws.amazon.com/dynamodb/pricing/
