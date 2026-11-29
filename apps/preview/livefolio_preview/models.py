from datetime import datetime
from enum import StrEnum
from typing import Annotated
import re

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator


Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")]
EnvironmentName = Annotated[str, Field(pattern=r"^[A-Z_][A-Z0-9_]*$", max_length=128)]


class DeploymentState(StrEnum):
    QUEUED = "QUEUED"
    VALIDATING = "VALIDATING"
    BUILDING = "BUILDING"
    IMAGE_READY = "IMAGE_READY"
    STARTING = "STARTING"
    HEALTH_CHECKING = "HEALTH_CHECKING"
    READY = "READY"
    STOPPING = "STOPPING"
    STOPPED = "STOPPED"
    FAILED = "FAILED"


class ActivationMode(StrEnum):
    PREWARM_ALL = "PREWARM_ALL"
    PREWARM_FIRST_N = "PREWARM_FIRST_N"
    MANUAL = "MANUAL"
    DISABLED = "DISABLED"


class ReplacementPolicy(StrEnum):
    INACTIVE_LRU = "INACTIVE_LRU"


class ProjectDomainState(StrEnum):
    DOMAIN_REQUIRED = "DOMAIN_REQUIRED"
    CREATING = "CREATING"
    PROVISIONING = "PROVISIONING"
    READY = "READY"
    PROVISION_FAILED = "PROVISION_FAILED"
    CAPACITY_BLOCKED = "CAPACITY_BLOCKED"
    RETIREMENT_REQUESTED = "RETIREMENT_REQUESTED"
    DISABLING = "DISABLING"
    CLEANUP_FAILED = "CLEANUP_FAILED"
    DELETED = "DELETED"


class DeploymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Annotated[int, Field(ge=1, le=1)] = 1
    requestId: Identifier
    portfolioDeploymentId: Identifier
    portfolioId: Identifier
    projectId: Identifier
    repositoryUrl: HttpUrl
    githubTokenSecretName: Annotated[str | None, Field(default=None, max_length=512, pattern=r"^/[A-Za-z0-9/_.\-]+$")] = None
    revision: Annotated[str, Field(min_length=1, max_length=255)]
    dockerfilePath: Annotated[str, Field(min_length=1, max_length=512)]
    containerPort: Annotated[int, Field(ge=1, le=65535)]
    healthCheckPath: Annotated[str, Field(pattern=r"^/[^\r\n]*$", max_length=256)]
    environmentVariables: dict[EnvironmentName, Annotated[str, Field(max_length=4096)]] = Field(max_length=100)
    secretNames: Annotated[list[EnvironmentName], Field(max_length=100)]

    @field_validator("repositoryUrl")
    @classmethod
    def public_github_repository(cls, value: HttpUrl) -> HttpUrl:
        if (value.scheme != "https" or value.host != "github.com" or value.username or value.password or value.query or value.fragment
                or not re.fullmatch(r"/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/?", value.path or "")):
            raise ValueError("repositoryUrl must be an HTTPS GitHub repository URL")
        return value

    @field_validator("dockerfilePath")
    @classmethod
    def repository_relative_path(cls, value: str) -> str:
        normalized = value.replace("\\", "/")
        if normalized.startswith("/") or ":" in normalized.split("/")[0] or ".." in normalized.split("/"):
            raise ValueError("dockerfilePath must stay inside the repository")
        return value

    @model_validator(mode="after")
    def environment_and_secrets_do_not_overlap(self) -> "DeploymentRequest":
        overlap = set(self.environmentVariables).intersection(self.secretNames)
        if overlap:
            raise ValueError(f"variables cannot be both normal and secret: {', '.join(sorted(overlap))}")
        if len(self.secretNames) != len(set(self.secretNames)):
            raise ValueError("secretNames must be unique")
        return self


class DeploymentAccepted(BaseModel):
    requestId: str
    jobId: str
    projectId: str
    state: DeploymentState
    duplicate: bool


class DeploymentStatus(BaseModel):
    requestFingerprint: str | None = None
    replacedTaskArn: str | None = None
    jobId: str
    portfolioId: str | None = None
    projectId: str
    state: DeploymentState
    createdAt: datetime | None = None
    containerPort: int | None = None
    healthCheckPath: str | None = None
    environmentVariables: dict[str, str] = Field(default_factory=dict)
    secretNames: list[str] = Field(default_factory=list)
    secretArn: str | None = None
    secretVersionId: str | None = None
    executionRoleArn: str | None = None
    commitSha: str | None = None
    imageUri: str | None = None
    safeFailureReason: str | None = None
    codebuildBuildId: str | None = None  # set by the deployment worker; lets the backend read the build log


class PreviewAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requestId: Identifier
    portfolioId: Identifier
    projectId: Identifier
    visitorSessionId: Identifier | None = None
    deploymentJobId: Identifier | None = None


class PreviewStatus(BaseModel):
    projectId: str
    state: DeploymentState
    portfolioId: str | None = None
    previewSessionId: str | None = None
    previewUrl: str | None = None
    taskArn: str | None = None
    taskDefinitionArn: str | None = None
    deploymentJobId: str | None = None
    safeFailureReason: str | None = None
    startedAt: datetime | None = None
    lastVisitedAt: datetime | None = None


class RuntimePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activationMode: ActivationMode = ActivationMode.PREWARM_ALL
    prewarmProjectCount: Annotated[int, Field(ge=0, le=100)] = 3
    maxRunningContainersPerPortfolio: Annotated[int, Field(ge=1, le=100)] = 5
    allowActiveOverflow: bool = True
    idleTimeoutMinutes: Annotated[int, Field(ge=5, le=10)] = 10
    replacementPolicy: ReplacementPolicy = ReplacementPolicy.INACTIVE_LRU
    heartbeatIntervalSeconds: Annotated[int, Field(ge=10, le=60)] = 30
    sessionExpirationSeconds: Annotated[int, Field(ge=30, le=300)] = 90
    startupTimeoutSeconds: Annotated[int, Field(ge=30, le=900)] = 180


class PortfolioVisit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requestId: Identifier
    portfolioId: Identifier
    projectIds: Annotated[list[Identifier], Field(max_length=100)]
    deploymentJobIds: dict[Identifier, Identifier] = Field(default_factory=dict, max_length=100)

    @model_validator(mode="after")
    def deployment_projects_are_eligible(self):
        if not set(self.deploymentJobIds).issubset(self.projectIds):
            raise ValueError("deployment references must belong to eligible projects")
        return self

    @field_validator("projectIds")
    @classmethod
    def projects_are_unique(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("projectIds must be unique")
        return value


class VisitorSession(BaseModel):
    visitorSessionId: str
    portfolioId: str
    allowedProjectIds: list[str]
    deploymentJobIds: dict[str, str] = Field(default_factory=dict)
    activeProjectId: str | None = None
    lastHeartbeatAt: datetime
    expiresAt: datetime


class VisitorHeartbeat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    portfolioId: Identifier
    visitorSessionId: Identifier
    activeProjectId: Identifier | None = None


class PortfolioRuntimeStatus(BaseModel):
    portfolioId: str
    visitorSessionId: str
    policy: RuntimePolicy
    previews: list[PreviewStatus]


class RuntimeLaunchSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requestId: Identifier
    portfolioId: Identifier
    projectId: Identifier
    previewSessionId: Identifier
    imageUri: Annotated[str, Field(min_length=1, max_length=2048)]
    containerPort: Annotated[int, Field(ge=1, le=65535)]
    secretArn: str | None = None
    secretVersionId: str | None = None
    secretNames: list[str] = Field(default_factory=list)
    executionRoleArn: str | None = None
    environmentVariables: dict[EnvironmentName, Annotated[str, Field(max_length=4096)]] = Field(
        default_factory=dict
    )


class RuntimeTask(BaseModel):
    projectId: str
    taskArn: str
    taskDefinitionArn: str | None = None
    lastStatus: str
    desiredStatus: str | None = None
    stoppedReason: str | None = None


class ActiveProjectDeployment(BaseModel):
    portfolioId: str
    projectId: str
    jobId: str
    commitSha: str
    imageUri: str
    containerPort: int
    healthCheckPath: str
    environmentVariables: dict[str, str] = Field(default_factory=dict)
    secretNames: list[str] = Field(default_factory=list)
    secretArn: str | None = None
    secretVersionId: str | None = None
    executionRoleArn: str | None = None
    createdAt: datetime


class RuntimeRoute(BaseModel):
    taskArn: str
    taskDefinitionArn: str | None = None
    portfolioId: str
    projectId: str
    previewSessionId: str
    distributionDomain: str
    routeToken: Annotated[str, Field(min_length=32, max_length=256)]
    containerPort: int
    healthCheckPath: str
    targetGroupArn: str | None = None
    listenerRuleArn: str | None = None


class ProjectDomain(BaseModel):
    projectId: str
    portfolioId: str
    state: ProjectDomainState
    routeToken: Annotated[str, Field(min_length=32, max_length=256)]
    callerReference: str
    distributionDomain: str
    distributionId: str | None = None
    etag: str | None = None
    retireAfter: datetime | None = None
    safeFailureReason: str | None = None


class ProjectDomainStatus(BaseModel):
    projectId: str
    portfolioId: str
    state: ProjectDomainState
    previewUrl: str | None = None
    retireAfter: datetime | None = None
    safeFailureReason: str | None = None


class ProjectDomainRetirement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requestId: Identifier
    portfolioId: Identifier


class ConfigurationRedeploy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requestId: Identifier
    portfolioId: Identifier
    secretNames: Annotated[list[EnvironmentName], Field(max_length=100)]
