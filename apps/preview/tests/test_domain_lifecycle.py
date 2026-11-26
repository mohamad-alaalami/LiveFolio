import importlib.util
import os
import sys
import types
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path

from botocore.exceptions import ClientError

os.environ.setdefault("PREVIEW_STATE_TABLE", "table")
os.environ.setdefault("PREVIEW_ALB_DNS_NAME", "preview-alb.example")
os.environ.setdefault("CLOUDFRONT_CACHE_POLICY_ID", "cache-disabled")
os.environ.setdefault("CLOUDFRONT_ORIGIN_REQUEST_POLICY_ID", "all-viewer")
os.environ.setdefault("DOMAIN_WARN_AT", "400")
os.environ.setdefault("DOMAIN_STOP_AT", "450")
os.environ.setdefault("PREVIEW_TASK_FAMILY_PREFIX", "livefolio-dev-previews")


def domain(state: str = "DOMAIN_REQUIRED") -> dict:
    return {
        "projectId": "project-one",
        "portfolioId": "portfolio-one",
        "state": state,
        "routeToken": "private-route-token-012345678901234567890123456789",
        "callerReference": "project-one-generation-one",
        "distributionDomain": "pending.invalid",
    }


class Table:
    def __init__(self) -> None:
        self.payload = domain()

    def scan(self, **_: object) -> dict:
        return {"Items": [{"payload": deepcopy(self.payload)}]}

    def get_item(self, **kwargs):
        return {}

    def put_item(self, **kwargs):
        return None

    def update_item(self, **kwargs: object) -> None:
        names = kwargs["ExpressionAttributeNames"]
        values = kwargs["ExpressionAttributeValues"]
        for index, placeholder in enumerate(names):
            self.payload[names[placeholder]] = values[f":v{index}"]


class CloudWatch:
    metric: dict | None = None

    def put_metric_data(self, **kwargs: object) -> None:
        self.metric = kwargs


class CloudFront:
    def __init__(self) -> None:
        self.distributions: dict[str, dict] = {}
        self.create_calls = 0
        self.deleted: list[str] = []
        self.fail_create = False
        self.fail_delete = False

    def list_distributions(self, **_: object) -> dict:
        items = [
            {
                "Id": identifier,
                "ARN": item["ARN"],
                "DomainName": item["DomainName"],
                "Comment": item["DistributionConfig"]["Comment"],
            }
            for identifier, item in self.distributions.items()
        ]
        return {"DistributionList": {"Quantity": len(items), "Items": items, "IsTruncated": False}}

    def create_distribution_with_tags(self, DistributionConfigWithTags: dict) -> dict:
        DistributionConfig = DistributionConfigWithTags["DistributionConfig"]
        self.create_calls += 1
        if self.fail_create:
            raise ClientError({"Error": {"Code": "Throttling", "Message": "secret-not-safe"}}, "CreateDistribution")
        identifier = f"EDIST{self.create_calls}"
        item = {
            "Id": identifier,
            "ARN": f"arn:aws:cloudfront::123:distribution/{identifier}",
            "DomainName": f"{identifier.lower()}.cloudfront.net",
            "Status": "InProgress",
            "DistributionConfig": deepcopy(DistributionConfig),
        }
        self.distributions[identifier] = item
        return {"Distribution": deepcopy(item)}

    def get_distribution(self, Id: str) -> dict:
        if Id not in self.distributions:
            raise ClientError({"Error": {"Code": "NoSuchDistribution"}}, "GetDistribution")
        return {"Distribution": deepcopy(self.distributions[Id])}

    def get_distribution_config(self, Id: str) -> dict:
        return {"ETag": "etag-current", "DistributionConfig": deepcopy(self.distributions[Id]["DistributionConfig"])}

    def update_distribution(self, Id: str, DistributionConfig: dict, **_: object) -> dict:
        self.distributions[Id]["DistributionConfig"] = deepcopy(DistributionConfig)
        self.distributions[Id]["Status"] = "InProgress"
        return {"ETag": "etag-disabled"}

    def delete_distribution(self, Id: str, **_: object) -> None:
        if self.fail_delete:
            raise ClientError({"Error": {"Code": "Throttling"}}, "DeleteDistribution")
        self.deleted.append(Id)
        del self.distributions[Id]


table = Table()
cloudfront = CloudFront()
cloudwatch = CloudWatch()
boto3 = types.SimpleNamespace(
    client=lambda name: cloudfront if name == "cloudfront" else types.SimpleNamespace(list_tasks=lambda **_: {"taskArns": []}) if name == "ecs" else cloudwatch,
    resource=lambda _: types.SimpleNamespace(Table=lambda _: table),
)
sys.modules["boto3"] = boto3

path = Path(__file__).parents[1] / "lambdas" / "domain_lifecycle.py"
spec = importlib.util.spec_from_file_location("domain_lifecycle_test", path)
module = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(module)


def reset() -> None:
    table.payload = domain()
    cloudfront.distributions = {}
    cloudfront.create_calls = 0
    cloudfront.deleted = []
    cloudfront.fail_create = False
    cloudfront.fail_delete = False


def test_create_and_poll_ready_keeps_token_origin_only() -> None:
    reset()
    module._reconcile(table.payload, 0)
    assert table.payload["state"] == "PROVISIONING"
    created = cloudfront.distributions[table.payload["distributionId"]]
    header = created["DistributionConfig"]["Origins"]["Items"][0]["CustomHeaders"]["Items"][0]
    assert header == {"HeaderName": "X-Livefolio-Route", "HeaderValue": domain()["routeToken"]}
    assert domain()["routeToken"] not in table.payload["distributionDomain"]

    created["Status"] = "Deployed"
    module._reconcile(table.payload, 1)
    assert table.payload["state"] == "READY"


def test_recovery_finds_created_distribution_without_duplicate() -> None:
    reset()
    config = module._distribution_config(table.payload)
    cloudfront.create_distribution_with_tags(
        DistributionConfigWithTags={"DistributionConfig": config, "Tags": {"Items": []}}
    )
    module._reconcile(table.payload, 1)
    assert cloudfront.create_calls == 1
    assert table.payload["state"] == "PROVISIONING"


def test_capacity_and_failure_are_safe_and_retryable() -> None:
    reset()
    module._reconcile(table.payload, 450)
    assert table.payload["state"] == "CAPACITY_BLOCKED"
    assert cloudfront.create_calls == 0

    table.payload = domain()
    cloudfront.fail_create = True
    module._reconcile(table.payload, 0)
    assert table.payload["state"] == "PROVISION_FAILED"
    assert table.payload["safeFailureReason"] == "Throttling"
    assert "secret-not-safe" not in table.payload["safeFailureReason"]
    cloudfront.fail_create = False
    module._reconcile(table.payload, 0)
    assert table.payload["state"] == "PROVISIONING"


def test_handler_never_crosses_application_ceiling_in_one_batch() -> None:
    reset()
    first = domain()
    second = {**domain(), "projectId": "project-two", "callerReference": "project-two-generation-one"}
    original_items = module._domain_items
    original_count = module._distribution_count
    module._domain_items = lambda: [{"payload": first}, {"payload": second}]
    module._distribution_count = lambda: 449
    try:
        module.handler({}, None)
    finally:
        module._domain_items = original_items
        module._distribution_count = original_count
    assert cloudfront.create_calls == 1


def test_handler_limits_new_distribution_requests_to_two_per_run() -> None:
    reset()
    domains = [
        {**domain(), "projectId": f"project-{index}", "callerReference": f"project-{index}-generation-one"}
        for index in range(3)
    ]
    original_items = module._domain_items
    original_count = module._distribution_count
    module._domain_items = lambda: [{"payload": item} for item in domains]
    module._distribution_count = lambda: 0
    try:
        module.handler({}, None)
    finally:
        module._domain_items = original_items
        module._distribution_count = original_count
    assert cloudfront.create_calls == 2


def test_retirement_waits_seven_days_then_disables_and_deletes() -> None:
    reset()
    module._reconcile(table.payload, 0)
    identifier = table.payload["distributionId"]
    cloudfront.distributions[identifier]["Status"] = "Deployed"
    table.payload["state"] = "RETIREMENT_REQUESTED"
    table.payload["retireAfter"] = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    module._reconcile(table.payload, 1)
    assert table.payload["state"] == "RETIREMENT_REQUESTED"

    table.payload["retireAfter"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    module._reconcile(table.payload, 1)
    assert table.payload["state"] == "DISABLING"
    assert cloudfront.distributions[identifier]["DistributionConfig"]["Enabled"] is False
    cloudfront.distributions[identifier]["Status"] = "Deployed"
    module._reconcile(table.payload, 1)
    assert table.payload["state"] == "DELETED"
    assert cloudfront.deleted == [identifier]


def test_cleanup_missing_distribution_is_idempotently_deleted() -> None:
    reset()
    table.payload.update({"state": "CLEANUP_FAILED", "distributionId": "missing"})
    module._reconcile(table.payload, 0)
    assert table.payload["state"] == "DELETED"


def test_cleanup_failure_is_recorded_and_retry_succeeds() -> None:
    reset()
    module._reconcile(table.payload, 0)
    identifier = table.payload["distributionId"]
    cloudfront.distributions[identifier]["Status"] = "Deployed"
    cloudfront.distributions[identifier]["DistributionConfig"]["Enabled"] = False
    table.payload["state"] = "DISABLING"
    cloudfront.fail_delete = True
    module._reconcile(table.payload, 1)
    assert table.payload["state"] == "CLEANUP_FAILED"
    assert table.payload["safeFailureReason"] == "Throttling"
    cloudfront.fail_delete = False
    module._reconcile(table.payload, 1)
    assert table.payload["state"] == "DELETED"
