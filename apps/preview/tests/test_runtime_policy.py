from datetime import datetime, timedelta, timezone

from livefolio_preview.adapters import InMemoryDeploymentStore
from livefolio_preview.models import (
    ActiveProjectDeployment,
    ActivationMode,
    DeploymentState,
    PortfolioVisit,
    PreviewAction,
    ProjectDomain,
    ProjectDomainState,
    RuntimePolicy,
    VisitorHeartbeat,
    RuntimeTask,
)
from livefolio_preview.service import PreviewService


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 14, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now


def make_service(policy: RuntimePolicy) -> tuple[PreviewService, Clock, InMemoryDeploymentStore]:
    clock = Clock()
    store = InMemoryDeploymentStore()
    store.save_policy(policy)
    return PreviewService(store=store, clock=clock), clock, store


def visit(service: PreviewService, portfolio: str, projects: list[str], request: str = "visit") -> str:
    result = service.open_portfolio(
        PortfolioVisit(requestId=request, portfolioId=portfolio, projectIds=projects,
            deploymentJobIds={project: service.store.get_active_deployment(project).jobId for project in projects} if service.runtime else {})
    )
    return result.visitorSessionId


def test_prewarm_first_n_is_distinct_from_soft_maximum_m() -> None:
    service, _, _ = make_service(
        RuntimePolicy(
            activationMode=ActivationMode.PREWARM_FIRST_N,
            prewarmProjectCount=2,
            maxRunningContainersPerPortfolio=4,
        )
    )
    visit(service, "portfolio-nm", ["p1", "p2", "p3", "p4", "p5"])
    assert {p.projectId for p in service.reconcile("portfolio-nm") if p.state in {DeploymentState.STARTING, DeploymentState.READY}} == {"p1", "p2"}


def test_requested_project_replaces_oldest_never_visited_inactive_preview() -> None:
    service, clock, _ = make_service(
        RuntimePolicy(maxRunningContainersPerPortfolio=2)
    )
    session = visit(service, "portfolio-lru", ["old", "new", "requested"], "visit-lru")
    clock.now += timedelta(seconds=1)
    started = service.start(
        PreviewAction(
            requestId="start-requested",
            portfolioId="portfolio-lru",
            projectId="requested",
            visitorSessionId=session,
        )
    )
    assert started.state == DeploymentState.STARTING
    assert service.preview_status("old").state == DeploymentState.STOPPED
    assert service.preview_status("new").state == DeploymentState.STARTING


def test_active_projects_can_overflow_soft_limit() -> None:
    service, _, _ = make_service(
        RuntimePolicy(
            activationMode=ActivationMode.MANUAL,
            maxRunningContainersPerPortfolio=1,
            allowActiveOverflow=True,
        )
    )
    eligible = ["project-one", "project-two"]
    first_session = visit(service, "portfolio-overflow", eligible, "visitor-one")
    second_session = visit(service, "portfolio-overflow", eligible, "visitor-two")
    service.start(
        PreviewAction(
            requestId="start-one",
            portfolioId="portfolio-overflow",
            projectId="project-one",
            visitorSessionId=first_session,
        )
    )
    service.start(
        PreviewAction(
            requestId="start-two",
            portfolioId="portfolio-overflow",
            projectId="project-two",
            visitorSessionId=second_session,
        )
    )
    running = [p for p in service.reconcile("portfolio-overflow") if p.state == DeploymentState.STARTING]
    assert {p.projectId for p in running} == {"project-one", "project-two"}


def test_inactive_preview_stops_after_idle_timeout() -> None:
    service, clock, _ = make_service(RuntimePolicy(idleTimeoutMinutes=5))
    visit(service, "portfolio-idle", ["idle-project"])
    clock.now += timedelta(minutes=5)
    assert service.reconcile("portfolio-idle")[0].state == DeploymentState.STOPPED


def test_heartbeat_cannot_start_a_stopped_preview() -> None:
    service, _, _ = make_service(RuntimePolicy(activationMode=ActivationMode.MANUAL))
    session = visit(service, "portfolio-heartbeat", ["allowed-project"])

    try:
        service.heartbeat(
            VisitorHeartbeat(
                portfolioId="portfolio-heartbeat",
                visitorSessionId=session,
                activeProjectId="allowed-project",
            )
        )
    except RuntimeError as error:
        assert str(error) == "preview is not running; use Launch Preview"
    else:
        raise AssertionError("heartbeat started a stopped preview")

    assert service.preview_status("allowed-project").state == DeploymentState.STOPPED


def test_session_rejects_projects_outside_published_portfolio() -> None:
    service, _, _ = make_service(RuntimePolicy(activationMode=ActivationMode.MANUAL))
    session = visit(service, "portfolio-bound", ["allowed-project"])

    try:
        service.start(
            PreviewAction(
                requestId="unauthorized-launch",
                portfolioId="portfolio-bound",
                projectId="other-project",
                visitorSessionId=session,
            )
        )
    except PermissionError as error:
        assert str(error) == "project is not allowed for this visitor session"
    else:
        raise AssertionError("session launched a project outside its allowed list")


def test_launch_and_stop_call_real_runtime_with_active_image() -> None:
    class Runtime:
        launched = None
        stopped = None

        def start(self, launch_spec):
            self.launched = launch_spec
            return RuntimeTask(
                projectId=launch_spec.projectId,
                taskArn="arn:task/project",
                taskDefinitionArn="arn:task-definition/project:1",
                lastStatus="PROVISIONING",
            )

        def stop(self, project_id: str, task_arn: str, reason: str):
            self.stopped = (project_id, task_arn, reason)
            return RuntimeTask(projectId=project_id, taskArn=task_arn, lastStatus="DEACTIVATING")

    clock = Clock()
    store = InMemoryDeploymentStore()
    store.save_policy(RuntimePolicy(activationMode=ActivationMode.MANUAL))
    store.save_active_deployment(
        ActiveProjectDeployment(
            portfolioId="portfolio-real",
            projectId="project-real",
            jobId="job-real",
            commitSha="abc123",
            imageUri="ecr.example/project-real:image",
            containerPort=3000,
            healthCheckPath="/health",
            environmentVariables={"NODE_ENV": "production"},
            createdAt=clock.now,
        )
    )
    runtime = Runtime()
    store.save_project_domain(
        ProjectDomain(
            projectId="project-real",
            portfolioId="portfolio-real",
            state=ProjectDomainState.READY,
            routeToken="route-token-that-is-at-least-thirty-two-bytes",
            callerReference="project-real-generation-one",
            distributionDomain="d111.cloudfront.net",
            distributionId="EDISTRIBUTION1",
        )
    )
    service = PreviewService(
        store=store,
        policy_store=store,
        runtime=runtime,
        clock=clock,
    )
    session = visit(service, "portfolio-real", ["project-real"], "visitor-real")
    started = service.start(
        PreviewAction(
            requestId="launch-real",
            deploymentJobId="job-real",
            portfolioId="portfolio-real",
            projectId="project-real",
            visitorSessionId=session,
        )
    )
    assert runtime.launched.imageUri == "ecr.example/project-real:image"
    assert started.taskArn == "arn:task/project"
    assert started.previewUrl == "https://d111.cloudfront.net"
    route = store.get_runtime_route("arn:task/project")
    assert route is not None
    assert route.routeToken == "route-token-that-is-at-least-thirty-two-bytes"
    assert route.distributionDomain in started.previewUrl

    stopped = service.stop(
        PreviewAction(
            requestId="stop-real",
            portfolioId="portfolio-real",
            projectId="project-real",
        )
    )
    assert stopped.state == DeploymentState.STOPPING
    assert runtime.stopped == ("project-real", "arn:task/project", "explicit preview stop")


def test_public_domain_status_never_exposes_route_token() -> None:
    service, _, store = make_service(RuntimePolicy())
    token = "private-route-token-012345678901234567890123456789"
    store.save_project_domain(
        ProjectDomain(
            projectId="project-safe",
            portfolioId="portfolio-safe",
            state=ProjectDomainState.READY,
            routeToken=token,
            callerReference="project-safe-generation-one",
            distributionDomain="dsafe.cloudfront.net",
            distributionId="EDISTSAFE",
        )
    )
    response = service.project_domain_status("project-safe").model_dump(mode="json")
    assert response["previewUrl"] == "https://dsafe.cloudfront.net"
    assert "routeToken" not in response
    assert token not in str(response)
