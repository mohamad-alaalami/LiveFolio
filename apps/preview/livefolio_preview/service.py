from collections.abc import Callable
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import uuid4

from .adapters import InMemoryDeploymentQueue, InMemoryDeploymentStore
from .models import (
    ActivationMode,
    DeploymentAccepted,
    DeploymentRequest,
    DeploymentState,
    DeploymentStatus,
    PortfolioRuntimeStatus,
    PortfolioVisit,
    PreviewAction,
    PreviewStatus,
    RuntimePolicy,
    RuntimeLaunchSpec,
    RuntimeRoute,
    ProjectDomainState,
    ProjectDomainStatus,
    VisitorHeartbeat,
    VisitorSession,
)
from .ports import DeploymentQueue, DeploymentStore, PreviewRuntime, RuntimePolicyStore


RUNNING_STATES = {
    DeploymentState.STARTING,
    DeploymentState.HEALTH_CHECKING,
    DeploymentState.READY,
}


class PreviewService:
    """Preview build and runtime policy service with replaceable AWS adapters."""

    def __init__(
        self,
        store: DeploymentStore | None = None,
        queue: DeploymentQueue | None = None,
        policy_store: RuntimePolicyStore | None = None,
        runtime: PreviewRuntime | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store or InMemoryDeploymentStore()
        self.queue = queue or InMemoryDeploymentQueue()
        self.policy_store = policy_store or self.store
        self.runtime = runtime
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def _lock(self):
        return self.store.lock if isinstance(self.store, InMemoryDeploymentStore) else nullcontext()

    def deploy(self, request: DeploymentRequest) -> DeploymentAccepted:
        with self._lock():
            existing = self.store.get_request(request.requestId)
            if existing:
                return existing.model_copy(update={"duplicate": True})
            job_id = f"job-{uuid4().hex}"
            accepted = DeploymentAccepted(
                requestId=request.requestId,
                jobId=job_id,
                projectId=request.projectId,
                state=DeploymentState.QUEUED,
                createdAt=self.clock(),
                duplicate=False,
            )
            deployment = DeploymentStatus(
                jobId=job_id,
                portfolioId=request.portfolioId,
                projectId=request.projectId,
                state=DeploymentState.QUEUED,
                containerPort=request.containerPort,
                healthCheckPath=request.healthCheckPath,
                environmentVariables=request.environmentVariables,
                secretNames=request.secretNames,
            )
            self.store.save_request(accepted)
            self.store.save_deployment(deployment)
            self.queue.enqueue(job_id, request)
            return accepted

    def deployment_status(self, job_id: str) -> DeploymentStatus | None:
        return self.store.get_deployment(job_id)

    def get_policy(self) -> RuntimePolicy:
        return self.policy_store.get_policy()

    def update_policy(self, policy: RuntimePolicy) -> RuntimePolicy:
        self.policy_store.save_policy(policy)
        return policy

    def open_portfolio(self, visit: PortfolioVisit) -> PortfolioRuntimeStatus:
        """Create an idempotent visitor session and prewarm eligible projects."""
        with self._lock():
            now = self.clock()
            self._reconcile(visit.portfolioId, now)
            policy = self.policy_store.get_policy()
            session_id = "vs-" + sha256(visit.requestId.encode()).hexdigest()[:32]
            existing_session = self.store.get_visitor_session(session_id)
            session = VisitorSession(
                visitorSessionId=session_id,
                portfolioId=visit.portfolioId,
                allowedProjectIds=visit.projectIds,
                activeProjectId=(
                    existing_session.activeProjectId
                    if existing_session and existing_session.portfolioId == visit.portfolioId
                    else None
                ),
                lastHeartbeatAt=now,
                expiresAt=now + timedelta(seconds=policy.sessionExpirationSeconds),
            )
            self.store.save_visitor_session(session)

            if policy.activationMode == ActivationMode.PREWARM_ALL:
                prewarm_ids = visit.projectIds[: policy.maxRunningContainersPerPortfolio]
            elif policy.activationMode == ActivationMode.PREWARM_FIRST_N:
                count = min(policy.prewarmProjectCount, policy.maxRunningContainersPerPortfolio)
                prewarm_ids = visit.projectIds[:count]
            else:
                prewarm_ids = []

            for project_id in prewarm_ids:
                self._ensure_started(
                    visit.portfolioId,
                    project_id,
                    now,
                    request_id=f"{visit.requestId}-{project_id}"[:128],
                    protect_active=False,
                )

            return PortfolioRuntimeStatus(
                portfolioId=visit.portfolioId,
                visitorSessionId=session_id,
                policy=policy,
                previews=self.store.list_previews(visit.portfolioId),
            )

    def heartbeat(self, heartbeat: VisitorHeartbeat) -> VisitorSession:
        with self._lock():
            now = self.clock()
            self._reconcile(heartbeat.portfolioId, now)
            session = self.store.get_visitor_session(heartbeat.visitorSessionId)
            if session is None or session.portfolioId != heartbeat.portfolioId:
                raise LookupError("visitor session not found or expired")
            if (
                heartbeat.activeProjectId is not None
                and heartbeat.activeProjectId not in session.allowedProjectIds
            ):
                raise PermissionError("project is not allowed for this visitor session")
            if heartbeat.activeProjectId is not None:
                preview = self.store.get_preview(heartbeat.activeProjectId)
                if (
                    preview is None
                    or preview.portfolioId != heartbeat.portfolioId
                    or preview.state not in RUNNING_STATES
                ):
                    raise RuntimeError("preview is not running; use Launch Preview")
            policy = self.policy_store.get_policy()
            session = session.model_copy(
                update={
                    "activeProjectId": heartbeat.activeProjectId,
                    "lastHeartbeatAt": now,
                    "expiresAt": now + timedelta(seconds=policy.sessionExpirationSeconds),
                }
            )
            self.store.save_visitor_session(session)
            if heartbeat.activeProjectId:
                self.store.save_preview(preview.model_copy(update={"lastVisitedAt": now}))
            return session

    def close_session(self, portfolio_id: str, session_id: str) -> bool:
        with self._lock():
            session = self.store.get_visitor_session(session_id)
            if session is None or session.portfolioId != portfolio_id:
                return False
            self.store.delete_visitor_session(session_id)
            return True

    def start(self, action: PreviewAction) -> PreviewStatus:
        with self._lock():
            now = self.clock()
            self._reconcile(action.portfolioId, now)
            policy = self.policy_store.get_policy()
            if policy.activationMode == ActivationMode.DISABLED:
                raise PermissionError("preview runtime is disabled")
            if action.visitorSessionId:
                session = self.store.get_visitor_session(action.visitorSessionId)
                if session is None or session.portfolioId != action.portfolioId:
                    raise LookupError("visitor session not found or expired")
                if action.projectId not in session.allowedProjectIds:
                    raise PermissionError("project is not allowed for this visitor session")
                self.store.save_visitor_session(
                    session.model_copy(
                        update={
                            "activeProjectId": action.projectId,
                            "lastHeartbeatAt": now,
                            "expiresAt": now + timedelta(seconds=policy.sessionExpirationSeconds),
                        }
                    )
                )
            return self._ensure_started(
                action.portfolioId,
                action.projectId,
                now,
                request_id=action.requestId,
            )

    def _ensure_started(
        self,
        portfolio_id: str,
        project_id: str,
        now: datetime,
        request_id: str,
        protect_active: bool = True,
    ) -> PreviewStatus:
        existing = self.store.get_preview(project_id)
        if existing and existing.portfolioId not in {None, portfolio_id}:
            raise ValueError("project belongs to another portfolio")
        if existing and existing.state in RUNNING_STATES:
            if protect_active:
                existing = existing.model_copy(update={"lastVisitedAt": now})
                self.store.save_preview(existing)
            return existing

        policy = self.policy_store.get_policy()
        running = [p for p in self.store.list_previews(portfolio_id) if p.state in RUNNING_STATES]
        if len(running) >= policy.maxRunningContainersPerPortfolio:
            active_ids = self._active_project_ids(portfolio_id, now)
            inactive = [p for p in running if p.projectId not in active_ids]
            if inactive:
                victim = min(
                    inactive,
                    key=lambda p: p.lastVisitedAt or p.startedAt or datetime.min.replace(tzinfo=timezone.utc),
                )
                self._stop_running_preview(victim, "replaced by requested preview")
            elif not policy.allowActiveOverflow:
                raise RuntimeError("all preview capacity is actively in use")

        preview_session_id = f"preview-{uuid4().hex}"
        task_arn = None
        task_definition_arn = None
        preview_url = None
        if self.runtime is not None:
            deployment = self.store.get_active_deployment(project_id)
            if deployment is None or deployment.portfolioId != portfolio_id:
                raise LookupError("project has no successful active deployment")
            domain = self.store.get_project_domain(project_id)
            if domain is None or domain.portfolioId != portfolio_id:
                raise LookupError("project domain has not been provisioned")
            if domain.state != ProjectDomainState.READY:
                raise RuntimeError(f"project domain is not ready: {domain.state}")
            task = self.runtime.start(
                RuntimeLaunchSpec(
                    requestId=request_id,
                    portfolioId=portfolio_id,
                    projectId=project_id,
                    previewSessionId=preview_session_id,
                    imageUri=deployment.imageUri,
                    containerPort=deployment.containerPort,
                    environmentVariables=deployment.environmentVariables,
                )
            )
            task_arn = getattr(task, "taskArn")
            task_definition_arn = getattr(task, "taskDefinitionArn")
            preview_url = f"https://{domain.distributionDomain}"
            self.store.save_runtime_route(
                RuntimeRoute(
                    taskArn=task_arn,
                    taskDefinitionArn=task_definition_arn,
                    portfolioId=portfolio_id,
                    projectId=project_id,
                    previewSessionId=preview_session_id,
                    distributionDomain=domain.distributionDomain,
                    routeToken=domain.routeToken,
                    containerPort=deployment.containerPort,
                    healthCheckPath=deployment.healthCheckPath,
                )
            )

        status = PreviewStatus(
            projectId=project_id,
            portfolioId=portfolio_id,
            state=DeploymentState.STARTING,
            previewSessionId=preview_session_id,
            previewUrl=preview_url,
            taskArn=task_arn,
            taskDefinitionArn=task_definition_arn,
            startedAt=now,
            lastVisitedAt=now if protect_active else None,
        )
        self.store.save_preview(status)
        return status

    def stop(self, action: PreviewAction) -> PreviewStatus:
        with self._lock():
            existing = self.store.get_preview(action.projectId)
            if existing and existing.portfolioId not in {None, action.portfolioId}:
                raise PermissionError("project belongs to another portfolio")
            if existing:
                return self._stop_running_preview(existing, "explicit preview stop")
            status = PreviewStatus(projectId=action.projectId, portfolioId=action.portfolioId, state=DeploymentState.STOPPED)
            self.store.save_preview(status)
            return status

    def preview_status(self, project_id: str) -> PreviewStatus:
        return self.store.get_preview(project_id) or PreviewStatus(
            projectId=project_id,
            state=DeploymentState.STOPPED,
        )

    def project_domain_status(self, project_id: str) -> ProjectDomainStatus:
        domain = self.store.get_project_domain(project_id)
        if domain is None:
            raise LookupError("project domain not found")
        return ProjectDomainStatus(
            projectId=domain.projectId,
            portfolioId=domain.portfolioId,
            state=domain.state,
            previewUrl=(
                f"https://{domain.distributionDomain}"
                if domain.state == ProjectDomainState.READY
                else None
            ),
            retireAfter=domain.retireAfter,
            safeFailureReason=domain.safeFailureReason,
        )

    def request_domain_retirement(self, portfolio_id: str, project_id: str) -> ProjectDomainStatus:
        with self._lock():
            domain = self.store.get_project_domain(project_id)
            if domain is None or domain.portfolioId != portfolio_id:
                raise LookupError("project domain not found")
            if domain.state != ProjectDomainState.DELETED:
                domain = domain.model_copy(
                    update={
                        "state": ProjectDomainState.RETIREMENT_REQUESTED,
                        "retireAfter": self.clock() + timedelta(days=7),
                        "safeFailureReason": None,
                    }
                )
                self.store.save_project_domain(domain)
            return self.project_domain_status(project_id)

    def reconcile(self, portfolio_id: str) -> list[PreviewStatus]:
        with self._lock():
            self._reconcile(portfolio_id, self.clock())
            return self.store.list_previews(portfolio_id)

    def _reconcile(self, portfolio_id: str, now: datetime) -> None:
        for session in self.store.list_visitor_sessions(portfolio_id):
            if session.expiresAt <= now:
                self.store.delete_visitor_session(session.visitorSessionId)

        active_ids = self._active_project_ids(portfolio_id, now)
        idle_before = now - timedelta(minutes=self.policy_store.get_policy().idleTimeoutMinutes)
        for preview in self.store.list_previews(portfolio_id):
            last_use = preview.lastVisitedAt or preview.startedAt
            if (
                preview.state in RUNNING_STATES
                and preview.projectId not in active_ids
                and last_use is not None
                and last_use <= idle_before
            ):
                self._stop_running_preview(preview, "idle timeout")

    def _stop_running_preview(self, preview: PreviewStatus, reason: str) -> PreviewStatus:
        if self.runtime is not None and preview.taskArn:
            self.runtime.stop(preview.projectId, preview.taskArn, reason)
        stopped = preview.model_copy(update={"state": DeploymentState.STOPPED})
        self.store.save_preview(stopped)
        return stopped

    def _active_project_ids(self, portfolio_id: str, now: datetime) -> set[str]:
        return {
            session.activeProjectId
            for session in self.store.list_visitor_sessions(portfolio_id)
            if session.expiresAt > now and session.activeProjectId is not None
        }
