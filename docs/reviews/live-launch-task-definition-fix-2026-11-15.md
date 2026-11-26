# Live launch task-definition lookup correction

The first AWS portfolio visit returned 503. CloudTrail identified AccessDenied
for ecs:DescribeTaskDefinition on resource *. The earlier simulation matrix did
not exercise that action with its actual account-wide authorization resource.
No application task was created by the failed visit.

AWS does not support resource-level authorization for DescribeTaskDefinition:
https://docs.aws.amazon.com/service-authorization/latest/reference/list_ecs.html

The runtime now caches its own registered task-definition ARN under a key derived
from its preview family and configuration hash in the preview DynamoDB table.
Only the key, entity type and ARN are stored; environment/secret values are not
duplicated. AWS factory instances share this cache across cold starts. Local
test adapters use an in-memory cache. The unused DescribeTaskDefinition grant
was removed; no account-wide read permission was added. Registration and RunTask
remain restricted to preview families and the preview cluster.

Cache entries retain revision metadata, as before. External manual deregistration
can invalidate a cache entry; operators must remove the corresponding cache item
before retrying. A registration-success/cache-write-failure can leave a duplicate
metadata revision on retry, but cannot create a running task before the ARN has
been saved. No account-wide deregistration permission is granted.

Regression coverage: 63 preview tests passed, including Docker isolation,
unchanged-configuration reuse, changed-configuration registration and reuse by a
new adapter instance. The IAM matrix adds negative checks for account-wide and
platform DescribeTaskDefinition reads. AWS live acceptance will continue after
the tested update is published and applied.
