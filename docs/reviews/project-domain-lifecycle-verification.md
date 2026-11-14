# Project domain lifecycle verification

Date: 2026-11-14

Scope: implementation and review only. No Terraform/OpenTofu apply and no AWS
resource mutation were performed.

## Automated behavior coverage

The preview test suite covers:

- idempotent domain creation on the first successful build;
- permanent domain preservation across successful redeploys;
- automatic retirement cancellation when a successful redeploy occurs inside
  the seven-day recovery window, without rotating the domain or token;
- asynchronous create and `Deployed` polling;
- recovery after CloudFront creation but before state persistence, without a
  duplicate distribution;
- blocking new creation at the 450 application ceiling, including multiple
  domains processed by one worker invocation;
- limiting each scheduled worker run to two new distribution requests;
- retry after a safe provisioning failure;
- seven-day retirement delay, disable propagation, deletion, and idempotent
  cleanup when the distribution is already absent;
- origin token placement in the CloudFront origin configuration and ALB rule;
- exclusion of the origin token from the public status contract and safe
  failure messages; and
- normal preview policy, heartbeat, build, ECS event, API, and adapter behavior.

Command:

```text
cd apps/preview
../../.venv-preview/Scripts/python.exe -m pytest tests -q
```

Result: `39 passed`.

## Infrastructure validation and plan

The configuration passes formatting and validation with AWS provider 6.73.0
and archive provider 2.7.1. A read-only local OpenTofu plan was generated with
`-refresh=false`, the authenticated `livefolio-infra` profile, and the account's
default VPC plus two default subnets as temporary plan-only inputs.

Plan summary:

```text
Plan: 55 to add, 0 to change, 0 to destroy.
```

The plan includes the domain lifecycle Lambda, one-minute EventBridge schedule,
IAM policy, seven-day log retention, custom capacity metric alarm at 400, and
application stop threshold at 450. It does not contain individual CloudFront
distributions because those are asynchronous per-project resources.

The temporary VPC/subnet IDs are not approved deployment inputs. An apply must
use Dokmak's shared-network outputs and requires the remaining team approvals.

## Isolation finding

AWS documents that a CloudFront origin custom header overwrites a header with
the same name supplied by the viewer. A visitor-supplied
`X-Livefolio-Route` therefore cannot replace the distribution's random token.
The ALB only accepts the CloudFront origin-facing managed prefix list, and each
temporary ALB rule matches the protected token belonging to that permanent
project distribution. Tokens are not part of public API models, URLs, errors,
or logs.

## Updated cost

The one-minute lifecycle worker adds about 43,800 short Lambda invocations each
month, expected to remain inside Lambda's free allowances for course usage. One
custom CloudWatch metric/alarm can add roughly $0.40/month after applicable
free tiers. The updated low-usage preview estimate is $26-$33/month, centered
near $29/month. Individual standard CloudFront distributions have no fixed
hourly fee; requests and data transfer are aggregated at account usage rates.
