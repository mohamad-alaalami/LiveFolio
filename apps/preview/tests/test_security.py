import json
import pytest
from botocore.exceptions import ClientError
from livefolio_preview.project_secrets import ProjectSecrets, SecretUpdate
from livefolio_preview.models import RuntimeLaunchSpec
from livefolio_preview.ecs_runtime import EcsPreviewRuntime
from test_ecs_runtime import EcsClient, runtime


def test_retirement_cleans_up_secret_only_projects_without_creating_a_domain():
    from livefolio_preview.adapters import InMemoryDeploymentStore
    from livefolio_preview.service import PreviewService
    from livefolio_preview.models import ProjectDomainState

    table, client, iam = Table(), Secrets(), Iam()
    manager = ProjectSecrets(client, iam, table, environment="dev", account_id="123", region="us-east-1",
                             execution_policy='{"Version":"2012-10-17","Statement":[]}')
    manager.save("secret-only", SecretUpdate(requestId="save-only", portfolioId="owner", values={"KEY": "test-value"}))
    store = InMemoryDeploymentStore()
    service = PreviewService(store=store, secrets=manager)
    with pytest.raises(PermissionError):
        service.request_domain_retirement("other-owner", "secret-only")
    with pytest.raises(LookupError):
        service.request_domain_retirement("owner", "unknown-project")
    result = service.request_domain_retirement("owner", "secret-only")
    assert result.state == ProjectDomainState.RETIREMENT_REQUESTED
    assert result.retireAfter is not None
    assert store.get_project_domain("secret-only").distributionId is None


class Table:
    def __init__(self):
        self.items = {}

    def get_item(self, Key, **kwargs):
        return {"Item": self.items[Key["entityKey"]]} if Key["entityKey"] in self.items else {}

    def put_item(self, Item, **kwargs):
        old = self.items.get(Item["entityKey"])
        if kwargs.get("ConditionExpression") and old and old["portfolioId"] != Item["portfolioId"]:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem")
        self.items[Item["entityKey"]] = Item


class Secrets:
    def __init__(self):
        self.requests = []

    def create_secret(self, **kwargs):
        self.requests.append(kwargs)
        return {"ARN": "arn:aws:secretsmanager:us-east-1:123:secret:project-ABC123"}

    def describe_secret(self, **kwargs):
        return {"VersionIdsToStages": getattr(self, "stages", {})}

    def update_secret_version_stage(self, **kwargs):
        self.pinned = kwargs
        self.changes = getattr(self, "changes", []) + [kwargs]


class Iam:
    policy = None

    def create_role(self, **kwargs):
        return {"Role": {"Arn": "arn:aws:iam::123:role/project-execution"}}

    def put_role_policy(self, **kwargs):
        self.policy = json.loads(kwargs["PolicyDocument"])


def test_secret_values_stay_out_of_state_and_receipts_and_versions_are_project_bound():
    table, client, iam = Table(), Secrets(), Iam()
    manager = ProjectSecrets(client, iam, table, environment="dev", account_id="123", region="us-east-1", execution_policy='{"Version":"2012-10-17","Statement":[]}')
    request = SecretUpdate(requestId="request-one", portfolioId="owner-one", values={"DATABASE_URL": "private-test-value"})
    receipt = manager.save("project-one", request)
    assert "private-test-value" not in str(table.items)
    assert "private-test-value" not in receipt.model_dump_json()
    assert "private-test-value" not in repr(request)
    assert json.loads(client.requests[0]["SecretString"])["DATABASE_URL"] == "private-test-value"
    assert iam.policy["Statement"][0]["Resource"] == client.requests[0].get("ARN", "arn:aws:secretsmanager:us-east-1:123:secret:project-ABC123")
    metadata = manager.resolve("project-one", "owner-one", ["DATABASE_URL"])
    assert metadata["secretVersionId"] == receipt.versionId
    with pytest.raises(PermissionError):
        manager.resolve("project-one", "other-owner", ["DATABASE_URL"])
    with pytest.raises(ValueError):
        manager.resolve("project-one", "owner-one", ["OTHER_KEY"])


def test_ecs_pins_secret_version_only_in_application_and_has_no_task_credentials():
    client = EcsClient()
    runtime(client).start(RuntimeLaunchSpec(requestId="launch", portfolioId="owner", projectId="project", previewSessionId="session",
        imageUri="ecr/image", containerPort=3000, secretArn="arn:secret:one", secretVersionId="version-one",
        secretNames=["DATABASE_URL"], executionRoleArn="arn:role/project-one"))
    definition = client.registered
    assert "taskRoleArn" not in definition
    assert definition["executionRoleArn"] == "arn:role/project-one"
    app, proxy = definition["containerDefinitions"]
    assert app["secrets"] == [{"name": "DATABASE_URL", "valueFrom": "arn:secret:one:DATABASE_URL::version-one"}]
    assert "secrets" not in proxy
    assert "@sha256:" in proxy["image"]
    assert all(item["linuxParameters"]["capabilities"]["drop"] == ["ALL"] for item in [app, proxy])


def test_validation_never_reflects_submitted_secrets():
    from fastapi.testclient import TestClient
    from livefolio_preview.api import app
    response = TestClient(app).put("/v1/projects/project-one/secrets", json={
        "requestId": "request", "portfolioId": "owner", "values": {"bad-key": "do-not-reflect"}})
    assert response.status_code == 422
    assert "do-not-reflect" not in response.text


def test_secret_only_redeploy_reuses_image_and_pins_version_without_build():
    from datetime import datetime, timezone
    from livefolio_preview.adapters import InMemoryDeploymentStore
    from livefolio_preview.service import PreviewService
    from livefolio_preview.models import ActiveProjectDeployment, ProjectDomain, ProjectDomainState, ConfigurationRedeploy

    class Manager:
        version = "version-two"

        def resolve(self, *args):
            return {"secretArn": "arn:project-secret", "secretVersionId": self.version, "executionRoleArn": "arn:project-role"}

    store, manager = InMemoryDeploymentStore(), Manager()
    store.save_active_deployment(ActiveProjectDeployment(projectId="project", portfolioId="owner", jobId="build-job",
        commitSha="original-commit", imageUri="ecr/immutable-image", containerPort=3000, healthCheckPath="/health",
        secretNames=["DATABASE_URL"], secretVersionId="version-one", createdAt=datetime.now(timezone.utc)))
    store.save_project_domain(ProjectDomain(projectId="project", portfolioId="owner", state=ProjectDomainState.READY,
        routeToken="a" * 48, callerReference="fixed", distributionDomain="d1.cloudfront.net", distributionId="ED1"))
    service = PreviewService(store=store, secrets=manager)
    assert store.get_active_deployment("project").secretVersionId == "version-one"
    request = ConfigurationRedeploy(requestId="config-request", portfolioId="owner", secretNames=["DATABASE_URL"])
    service.redeploy_configuration("project", request)
    active = store.get_active_deployment("project")
    assert active.imageUri == "ecr/immutable-image" and active.commitSha == "original-commit"
    assert active.secretVersionId == "version-two"
    assert service.queue.messages == []
    manager.version = "version-three"
    assert service.redeploy_configuration("project", request).duplicate is True
    assert store.get_active_deployment("project").secretVersionId == "version-two"


def test_secret_retention_preserves_published_active_and_running_versions():
    from livefolio_preview.project_secrets import SecretRetention
    table, client, iam = Table(), Secrets(), Iam()
    manager = ProjectSecrets(client, iam, table, environment="dev", account_id="123", region="us-east-1", execution_policy='{"Version":"2012-10-17","Statement":[]}')
    receipt = manager.save("project-one", SecretUpdate(requestId="save", portfolioId="owner", values={"KEY": "value"}))
    published, running, unused = "a" * 64, "b" * 64, "c" * 64
    client.stages = {receipt.versionId: ["AWSCURRENT", "lf-pin-current"], published: ["lf-pin-published"], running: ["lf-pin-running"], unused: ["lf-pin-unused"]}
    table.items["PROJECT#project-one"] = {"payload": {"secretVersionId": receipt.versionId}}
    table.items["PREVIEW#project-one"] = {"payload": {"deploymentJobId": "running-job"}}
    table.items["JOB#running-job"] = {"payload": {"secretVersionId": running}}
    result = manager.retain("project-one", SecretRetention(requestId="retention", portfolioId="owner", keepVersionIds=[published]))
    assert set(result["retainedVersionIds"]) == {receipt.versionId, published, running}
    assert client.changes == [{"SecretId": "arn:aws:secretsmanager:us-east-1:123:secret:project-ABC123", "VersionStage": "lf-pin-unused", "RemoveFromVersionId": unused}]
