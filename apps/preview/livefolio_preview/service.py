from collections.abc import Callable
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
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
    ActiveProjectDeployment,
    ProjectDomainState,
    ProjectDomain,
    ProjectDomainStatus,
    VisitorHeartbeat,
    VisitorSession,
)
from .ports import DeploymentQueue, DeploymentStore, PreviewRuntime, RuntimePolicyStore
from .routing_proxy import proxy_port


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
        secrets=None,
    ) -> None:
        self.store = store or InMemoryDeploymentStore()
        self.queue = queue or InMemoryDeploymentQueue()
        self.policy_store = policy_store or self.store
        self.runtime = runtime
        self.secrets = secrets
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def _lock(self):
        if isinstance(self.store, InMemoryDeploymentStore):
            return self.store.lock
        from coordination import state_lock
        return state_lock()

    def deploy(self, request: DeploymentRequest) -> DeploymentAccepted:
        with self._lock():
            fingerprint = sha256(request.model_dump_json().encode()).hexdigest()
            existing = self.store.get_request(request.requestId)
            if existing:
                prior = self.store.get_deployment(existing.jobId)
                if prior and (prior.projectId != request.projectId or prior.portfolioId != request.portfolioId):
                    raise PermissionError("request identifier belongs to another project")
                if prior and prior.requestFingerprint and prior.requestFingerprint != fingerprint:
                    raise ValueError("request identifier cannot be reused with different input")
                if prior and prior.state == DeploymentState.QUEUED:
                    self.queue.enqueue(existing.jobId, request)
                return existing.model_copy(update={"duplicate": True})
            domain = self.store.get_project_domain(request.projectId)
            if domain and (domain.portfolioId != request.portfolioId):
                raise PermissionError("project belongs to another portfolio")
            if domain and (domain.state in {ProjectDomainState.DISABLING, ProjectDomainState.CLEANUP_FAILED, ProjectDomainState.DELETED}
                    or (domain.retireAfter and domain.retireAfter <= self.clock())):
                raise RuntimeError("project retirement is irreversible; use a new project identifier")
            secret_metadata = self.secrets.resolve(request.projectId, request.portfolioId, request.secretNames) if self.secrets else {}
            if request.secretNames and not self.secrets and self.runtime:
                raise RuntimeError("project secret storage is not configured")
            job_id = "job-" + sha256(request.requestId.encode()).hexdigest()[:32]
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
                createdAt=self.clock(),
                portfolioId=request.portfolioId,
                requestFingerprint=fingerprint,
                projectId=request.projectId,
                state=DeploymentState.QUEUED,
                containerPort=request.containerPort,
                healthCheckPath=request.healthCheckPath,
                environmentVariables=request.environmentVariables,
                secretNames=request.secretNames,
                **secret_metadata,
            )
            self.store.save_deployment(deployment)
            self.store.save_request(accepted)
            self.queue.enqueue(job_id, request)
            return accepted

    def deployment_status(self, job_id: str) -> DeploymentStatus | None:
        return self.store.get_deployment(job_id)

    def redeploy_configuration(self, project_id, request):
        with self._lock():
            active = self.store.get_active_deployment(project_id)
            if not active or active.portfolioId != request.portfolioId:
                raise LookupError("project deployment not found")
            job_id = "config-" + sha256(f"{project_id}/{request.requestId}".encode()).hexdigest()[:32]
            prior = self.store.get_deployment(job_id)
            if prior:
                if prior.secretNames != request.secretNames:
                    raise ValueError("request identifier reused with different secret names")
                preview = self.store.get_preview(project_id)
                if preview and prior.replacedTaskArn and preview.taskArn == prior.replacedTaskArn and preview.state in RUNNING_STATES:
                    self._stop_running_preview(preview, "configuration redeployed")
                return DeploymentAccepted(requestId=request.requestId, jobId=job_id, projectId=project_id, state=DeploymentState.IMAGE_READY, duplicate=True)
            if len(request.secretNames) != len(set(request.secretNames)) or set(request.secretNames).intersection(active.environmentVariables):
                raise ValueError("secret names must be unique and separate from ordinary variables")
            domain = self.store.get_project_domain(project_id)
            if not domain or domain.state in {ProjectDomainState.DELETED, ProjectDomainState.DISABLING, ProjectDomainState.CLEANUP_FAILED} or (domain.retireAfter and domain.retireAfter <= self.clock()):
                raise RuntimeError("project domain cannot accept redeployment")
            if self.secrets is None:
                raise RuntimeError("project secret storage is not configured")
            if active.jobId == job_id:
                if active.secretNames != request.secretNames:
                    raise ValueError("request identifier reused with different secret names")
                metadata = {"secretArn": active.secretArn, "secretVersionId": active.secretVersionId, "executionRoleArn": active.executionRoleArn}
            else:
                metadata = self.secrets.resolve(project_id, request.portfolioId, request.secretNames)
            preview = self.store.get_preview(project_id)
            updated = active.model_copy(update={"jobId": job_id, "createdAt": self.clock(), "secretNames": request.secretNames,
                "secretArn": metadata.get("secretArn"), "secretVersionId": metadata.get("secretVersionId"), "executionRoleArn": metadata.get("executionRoleArn")})
            self.store.save_active_deployment(updated)
            if domain.state == ProjectDomainState.RETIREMENT_REQUESTED:
                self.store.save_project_domain(domain.model_copy(update={"state": ProjectDomainState.PROVISIONING if domain.distributionId else ProjectDomainState.DOMAIN_REQUIRED, "retireAfter": None}))
            self.store.save_deployment(DeploymentStatus(jobId=job_id, portfolioId=request.portfolioId, projectId=project_id,
                state=DeploymentState.IMAGE_READY, createdAt=self.clock(), commitSha=active.commitSha, imageUri=active.imageUri,
                containerPort=active.containerPort, healthCheckPath=active.healthCheckPath, environmentVariables=active.environmentVariables,
                secretNames=request.secretNames, replacedTaskArn=preview.taskArn if preview else None, **metadata))
            if preview and preview.state in RUNNING_STATES:
                self._stop_running_preview(preview, "configuration redeployed")
            return DeploymentAccepted(requestId=request.requestId, jobId=job_id, projectId=project_id, state=DeploymentState.IMAGE_READY, duplicate=False)

    def get_policy(self) -> RuntimePolicy:
        return self.policy_store.get_policy()

    def update_policy(self, policy: RuntimePolicy) -> RuntimePolicy:
        self.policy_store.save_policy(policy)
        return policy

    def open_portfolio(self, visit: PortfolioVisit) -> PortfolioRuntimeStatus:
        """Create an idempotent visitor session and prewarm eligible projects."""
        with self._lock():
            if self.runtime and set(visit.deploymentJobIds) != set(visit.projectIds):
                raise ValueError("published deployment bindings are required for every project")
            now = self.clock()
            self._reconcile(visit.portfolioId, now)
            policy = self.policy_store.get_policy()
            session_id = "vs-" + sha256(visit.requestId.encode()).hexdigest()[:32]
            existing_session = self.store.get_visitor_session(session_id)
            session = VisitorSession(
                visitorSessionId=session_id,
                portfolioId=visit.portfolioId,
                allowedProjectIds=visit.projectIds,
                deploymentJobIds=visit.deploymentJobIds,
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
                    deployment_job_id=visit.deploymentJobIds.get(project_id),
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
                if self.runtime and (not action.deploymentJobId or session.deploymentJobIds.get(action.projectId) != action.deploymentJobId):
                    raise PermissionError("deployment is not allowed for this visitor session")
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
                deployment_job_id=action.deploymentJobId,
            )

    def _ensure_started(
        self,
        portfolio_id: str,
        project_id: str,
        now: datetime,
        request_id: str,
        protect_active: bool = True,
        deployment_job_id: str | None = None,
    ) -> PreviewStatus:
        existing = self.store.get_preview(project_id)
        if existing and existing.portfolioId not in {None, portfolio_id}:
            raise ValueError("project belongs to another portfolio")
        if self.runtime is not None:
            deployment = self._resolve_runtime_deployment(project_id, portfolio_id, deployment_job_id)
            domain = self.store.get_project_domain(project_id)
            if not deployment or deployment.portfolioId != portfolio_id:
                raise LookupError("project has no successful active deployment")
            if not domain or domain.portfolioId != portfolio_id:
                raise LookupError("project domain has not been provisioned")
            if domain.state != ProjectDomainState.READY:
                raise RuntimeError("project domain is not ready")
        if existing and existing.state == DeploymentState.STOPPING:
            return existing
        if self.runtime and existing and existing.state in RUNNING_STATES and existing.deploymentJobId != deployment.jobId:
            return self._stop_running_preview(existing, "published deployment changed")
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

        preview_session_id = "preview-" + sha256(f"{project_id}/{request_id}/{deployment_job_id or ''}".encode()).hexdigest()[:32]
        if existing and existing.previewSessionId == preview_session_id and existing.state in {DeploymentState.STOPPED, DeploymentState.FAILED}:
            return existing
        task_arn = None
        task_definition_arn = None
        preview_url = None
        if self.runtime is not None:
            deployment = self._resolve_runtime_deployment(project_id, portfolio_id, deployment_job_id)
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
                    secretArn=deployment.secretArn,
                    secretVersionId=deployment.secretVersionId,
                    secretNames=deployment.secretNames,
                    executionRoleArn=deployment.executionRoleArn,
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
                    containerPort=proxy_port(deployment.containerPort),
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
            deploymentJobId=deployment.jobId if self.runtime else None,
            startedAt=now,
            lastVisitedAt=now if protect_active else None,
        )
        self.store.save_preview(status)
        return status

    def _resolve_runtime_deployment(self, project_id, portfolio_id, job_id):
        active = self.store.get_active_deployment(project_id)
        if active and active.portfolioId == portfolio_id and active.jobId == job_id:
            return active
        if not job_id:
            return active
        job = self.store.get_deployment(job_id)
        if not job or job.projectId != project_id or job.portfolioId != portfolio_id:
            raise PermissionError("deployment does not belong to this project")
        if job.state != DeploymentState.IMAGE_READY or not job.imageUri or not job.commitSha or not job.createdAt:
            raise RuntimeError("selected deployment is not ready")
        return ActiveProjectDeployment(**{field: getattr(job, field) for field in ActiveProjectDeployment.model_fields})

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
            if domain is None:
                if not self.secrets or not self.secrets.has_saved_secrets(project_id, portfolio_id):
                    raise LookupError("project domain not found")
                # A developer can save secrets and delete the project before
                # its first successful build. Retire those resources without
                # allocating a CloudFront distribution solely for cleanup.
                domain = ProjectDomain(projectId=project_id, portfolioId=portfolio_id,
                    state=ProjectDomainState.DOMAIN_REQUIRED, routeToken=uuid4().hex + uuid4().hex,
                    callerReference="lf-retire-" + uuid4().hex, distributionDomain="")
            if domain.portfolioId != portfolio_id:
                raise LookupError("project domain not found")
            preview = self.store.get_preview(project_id)
            if preview and preview.state in RUNNING_STATES:
                self._stop_running_preview(preview, "project retirement requested")
            if domain.state not in {
                ProjectDomainState.DELETED, ProjectDomainState.RETIREMENT_REQUESTED,
                ProjectDomainState.DISABLING, ProjectDomainState.CLEANUP_FAILED,
            }:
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
        stopped = preview.model_copy(update={"state": DeploymentState.STOPPING if self.runtime and preview.taskArn else DeploymentState.STOPPED})
        self.store.save_preview(stopped)
        return stopped

    def _active_project_ids(self, portfolio_id: str, now: datetime) -> set[str]:
        return {
            session.activeProjectId
            for session in self.store.list_visitor_sessions(portfolio_id)
            if session.expiresAt > now and session.activeProjectId is not None
        }
