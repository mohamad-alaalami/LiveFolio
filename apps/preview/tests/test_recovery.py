from datetime import timedelta
import types
import sys
import pytest
from botocore.exceptions import ClientError
from livefolio_preview.models import ProjectDomain, ProjectDomainState, RuntimePolicy
from test_runtime_policy import make_service
from test_ecs_runtime import EcsClient, runtime, spec
import coordination


def test_retirement_retries_preserve_deadline_and_stop_repeated_rescheduling():
    service, clock, store = make_service(RuntimePolicy())
    store.save_project_domain(ProjectDomain(projectId="project", portfolioId="owner", state=ProjectDomainState.READY,
        routeToken="a" * 48, callerReference="original", distributionDomain="d1.cloudfront.net", distributionId="ED1"))
    first = service.request_domain_retirement("owner", "project")
    clock.now += timedelta(days=2)
    second = service.request_domain_retirement("owner", "project")
    assert first.retireAfter == second.retireAfter
    assert first.retireAfter == clock.now + timedelta(days=5)
    with pytest.raises(LookupError):
        service.request_domain_retirement("other-owner", "project")


def test_interrupted_launch_recovers_existing_task_without_registering_another_definition():
    class Existing(EcsClient):
        registered = None

        def list_tasks(self, **kwargs):
            return {"taskArns": ["arn:task/one"]}

    client = Existing()
    result = runtime(client).start(spec())
    assert result.taskArn == "arn:task/one"
    assert client.registered is None


def test_distributed_lease_rejects_concurrent_operation_and_releases(monkeypatch):
    class Table:
        owner = None

        def put_item(self, Item, **kwargs):
            if self.owner:
                raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem")
            self.owner = Item["owner"]

        def delete_item(self, **kwargs):
            assert kwargs["ExpressionAttributeValues"][":owner"] == self.owner
            self.owner = None

    table = Table()
    monkeypatch.setenv("LIVEFOLIO_STATE_LOCKING", "1")
    monkeypatch.setenv("PREVIEW_STATE_TABLE", "test")
    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(resource=lambda _: types.SimpleNamespace(Table=lambda _: table)))
    with coordination.state_lock():
        with pytest.raises(RuntimeError, match="busy"):
            with coordination.state_lock():
                pytest.fail("concurrent lease acquired")
    assert table.owner is None


def test_cleanup_failure_cannot_delete_before_retirement_deadline():
    from test_domain_lifecycle import module, table, reset
    from datetime import datetime, timezone
    reset()
    table.payload.update(state="CLEANUP_FAILED", retireAfter=(datetime.now(timezone.utc) + timedelta(days=5)).isoformat())
    module._reconcile(table.payload, 0)
    assert table.payload["state"] == "CLEANUP_FAILED"


def test_public_visits_fail_closed_without_published_version_bindings():
    from livefolio_preview.models import PortfolioVisit
    service, _, _ = make_service(RuntimePolicy())
    service.runtime = object()
    with pytest.raises(ValueError, match="bindings"):
        service.open_portfolio(PortfolioVisit(requestId="visit", portfolioId="owner", projectIds=["project"]))


def test_session_cannot_launch_a_different_deployment():
    from livefolio_preview.models import PreviewAction, VisitorSession
    service, clock, store = make_service(RuntimePolicy())
    service.runtime = object()
    store.save_visitor_session(VisitorSession(visitorSessionId="session", portfolioId="owner", allowedProjectIds=["project"],
        deploymentJobIds={"project": "published-job"}, lastHeartbeatAt=clock.now, expiresAt=clock.now + timedelta(seconds=90)))
    with pytest.raises(PermissionError, match="deployment"):
        service.start(PreviewAction(requestId="launch", portfolioId="owner", projectId="project", visitorSessionId="session", deploymentJobId="draft-job"))


def test_historical_deployment_resolves_its_original_image_and_secret_version():
    from livefolio_preview.models import DeploymentStatus, DeploymentState
    service, clock, store = make_service(RuntimePolicy())
    store.save_deployment(DeploymentStatus(jobId="published-job", portfolioId="owner", projectId="project",
        state=DeploymentState.IMAGE_READY, createdAt=clock.now, imageUri="ecr/published-image", commitSha="published-commit",
        containerPort=3000, healthCheckPath="/health", secretVersionId="published-secret-version"))
    resolved = service._resolve_runtime_deployment("project", "owner", "published-job")
    assert resolved.imageUri == "ecr/published-image"
    assert resolved.secretVersionId == "published-secret-version"
    with pytest.raises(PermissionError):
        service._resolve_runtime_deployment("other-project", "owner", "published-job")
