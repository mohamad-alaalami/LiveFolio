from enum import StrEnum
from typing import Annotated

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


class DeploymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Annotated[int, Field(ge=1, le=1)] = 1
    requestId: Identifier
    portfolioDeploymentId: Identifier
    portfolioId: Identifier
    projectId: Identifier
    repositoryUrl: HttpUrl
    revision: Annotated[str, Field(min_length=1, max_length=255)]
    dockerfilePath: Annotated[str, Field(min_length=1, max_length=512)]
    containerPort: Annotated[int, Field(ge=1, le=65535)]
    healthCheckPath: Annotated[str, Field(pattern=r"^/", max_length=256)]
    environmentVariables: dict[EnvironmentName, Annotated[str, Field(max_length=4096)]]
    secretNames: Annotated[list[EnvironmentName], Field(max_length=100)]

    @field_validator("repositoryUrl")
    @classmethod
    def public_github_repository(cls, value: HttpUrl) -> HttpUrl:
        if value.scheme != "https" or value.host != "github.com":
            raise ValueError("repositoryUrl must be a public HTTPS GitHub repository URL")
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
    jobId: str
    projectId: str
    state: DeploymentState
    commitSha: str | None = None
    imageUri: str | None = None
    safeFailureReason: str | None = None


class PreviewAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requestId: Identifier
    projectId: Identifier


class PreviewStatus(BaseModel):
    projectId: str
    state: DeploymentState
    previewSessionId: str | None = None
    previewUrl: str | None = None
