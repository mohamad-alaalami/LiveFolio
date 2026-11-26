"""Project-bound secret versions. Values never enter DynamoDB or responses."""
import hashlib
import json
from datetime import datetime, timezone
from typing import Annotated

from botocore.exceptions import ClientError
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from .models import EnvironmentName, Identifier


class SecretUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requestId: Identifier
    portfolioId: Identifier
    values: dict[EnvironmentName, SecretStr] = Field(min_length=1, max_length=100)


class SecretReceipt(BaseModel):
    projectId: str
    portfolioId: str
    versionId: str
    names: list[str]


class SecretRetention(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requestId: Identifier
    portfolioId: Identifier
    keepVersionIds: list[Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]] = Field(min_length=1, max_length=16)


class ProjectSecrets:
    def __init__(self, client, iam, table, *, environment, account_id, region, execution_policy, execution_boundary=None):
        self.client, self.iam, self.table = client, iam, table
        self.environment, self.account_id, self.region = environment, account_id, region
        self.execution_policy = execution_policy
        self.execution_boundary = execution_boundary

    def save(self, project_id: str, request: SecretUpdate) -> SecretReceipt:
        self.bind(project_id, request.portfolioId)
        domain = self.table.get_item(Key={"entityKey": f"DOMAIN#{project_id}"}, ConsistentRead=True).get("Item", {}).get("payload", {})
        if domain.get("state") in {"DISABLING", "CLEANUP_FAILED", "DELETED"} or (domain.get("retireAfter") and datetime.fromisoformat(domain["retireAfter"].replace("Z", "+00:00")) <= datetime.now(timezone.utc)):
            raise RuntimeError("project is retiring or retired")
        name = f"/livefolio/{self.environment}/previews/projects/{project_id}/runtime"
        token = hashlib.sha256(f"{project_id}/{request.requestId}".encode()).hexdigest()
        value = json.dumps({key: secret.get_secret_value() for key, secret in request.values.items()}, separators=(",", ":"))
        if len(value.encode()) > 60000:
            raise ValueError("project secret exceeds 60000 bytes")
        try:
            result = self.client.create_secret(Name=name, ClientRequestToken=token, SecretString=value, Tags=[
                {"Key": "Project", "Value": "livefolio"}, {"Key": "Environment", "Value": self.environment},
                {"Key": "Workstream", "Value": "Previews"}, {"Key": "ProjectId", "Value": project_id},
                {"Key": "PortfolioId", "Value": request.portfolioId},
            ])
        except ClientError as error:
            if error.response["Error"]["Code"] != "ResourceExistsException":
                raise
            result = self.client.put_secret_value(SecretId=name, ClientRequestToken=token, SecretString=value)
        arn = result["ARN"]
        role_name = "lf-preview-" + hashlib.sha256(project_id.encode()).hexdigest()[:32]
        try:
            role = self.iam.create_role(
                RoleName=role_name, Path=f"/livefolio/{self.environment}/previews/projects/",
                **({"PermissionsBoundary": self.execution_boundary} if self.execution_boundary else {}),
                AssumeRolePolicyDocument=json.dumps({"Version": "2012-10-17", "Statement": [{
                    "Effect": "Allow", "Principal": {"Service": "ecs-tasks.amazonaws.com"},
                    "Action": "sts:AssumeRole", "Condition": {"StringEquals": {"aws:SourceAccount": self.account_id},
                    "ArnLike": {"aws:SourceArn": f"arn:aws:ecs:{self.region}:{self.account_id}:*"}}
                }]}),
                Tags=[{"Key": "ProjectId", "Value": project_id}, {"Key": "Workstream", "Value": "Previews"}],
            )["Role"]
        except ClientError as error:
            if error.response["Error"]["Code"] != "EntityAlreadyExists":
                raise
            role = self.iam.get_role(RoleName=role_name)["Role"]
        if self.execution_boundary and role.get("PermissionsBoundary", {}).get("PermissionsBoundaryArn") != self.execution_boundary:
            raise RuntimeError("project execution role has an unexpected permissions boundary")
        policy = json.loads(self.execution_policy)
        for statement in policy["Statement"]:
            if statement.get("Sid") == "WritePreviewLogs":
                groups = statement["Resource"] if isinstance(statement["Resource"], list) else [statement["Resource"]]
                statement["Resource"] = [f"{group.removesuffix(':*')}:log-stream:{kind}/{project_id}/*"
                                         for group in groups for kind in ("project", "proxy")]
        policy["Statement"].append({"Effect": "Allow", "Action": "secretsmanager:GetSecretValue", "Resource": arn})
        self.iam.put_role_policy(RoleName=role_name, PolicyName="project-runtime-execution", PolicyDocument=json.dumps(policy))
        payload = {"portfolioId": request.portfolioId, "projectId": project_id, "secretArn": arn,
                   "versionId": token, "names": sorted(request.values), "executionRoleArn": role["Arn"]}
        self.table.put_item(Item={"entityKey": f"SECRETS#{project_id}", "entityType": "PROJECT_SECRETS", "payload": payload})
        return SecretReceipt(projectId=project_id, portfolioId=request.portfolioId, versionId=token, names=sorted(request.values))

    def bind(self, project_id, portfolio_id):
        try:
            self.table.put_item(Item={"entityKey": f"OWNER#{project_id}", "entityType": "PROJECT_OWNER", "portfolioId": portfolio_id},
                ConditionExpression="attribute_not_exists(entityKey) OR portfolioId = :portfolio",
                ExpressionAttributeValues={":portfolio": portfolio_id})
        except ClientError as error:
            if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise PermissionError("project belongs to another portfolio") from None
            raise

    def has_saved_secrets(self, project_id, portfolio_id):
        metadata = self.table.get_item(Key={"entityKey": f"SECRETS#{project_id}"}, ConsistentRead=True).get("Item", {}).get("payload")
        if metadata and metadata["portfolioId"] != portfolio_id:
            raise PermissionError("project belongs to another portfolio")
        return bool(metadata)

    def resolve(self, project_id, portfolio_id, names):
        self.bind(project_id, portfolio_id)
        item = self.table.get_item(Key={"entityKey": f"SECRETS#{project_id}"}, ConsistentRead=True).get("Item", {}).get("payload")
        if not names:
            return {}
        if not item or item["portfolioId"] != portfolio_id or not set(names).issubset(item["names"]):
            raise ValueError("save the requested project secrets before deployment")
        # Prevent Secrets Manager's unlabeled-version garbage collection from
        # removing a version referenced by an immutable deployment/rollback.
        label = "lf-pin-" + item["versionId"][:24]
        stages = self.client.describe_secret(SecretId=item["secretArn"]).get("VersionIdsToStages", {})
        if label not in stages.get(item["versionId"], []):
            if len({stage for labels in stages.values() for stage in labels}) >= 20:
                raise ValueError("release unpublished secret-version pins before redeployment")
            self.client.update_secret_version_stage(SecretId=item["secretArn"], VersionStage=label, MoveToVersionId=item["versionId"])
        return {"secretArn": item["secretArn"], "secretVersionId": item["versionId"], "executionRoleArn": item["executionRoleArn"]}

    def retain(self, project_id, request: SecretRetention):
        """Backend declares published references; protect active/running versions too."""
        self.bind(project_id, request.portfolioId)
        def payload(key):
            return self.table.get_item(Key={"entityKey": key}, ConsistentRead=True).get("Item", {}).get("payload", {})
        metadata = payload(f"SECRETS#{project_id}")
        if not metadata:
            raise LookupError("project secrets not found")
        keep = set(request.keepVersionIds)
        active = payload(f"PROJECT#{project_id}")
        preview = payload(f"PREVIEW#{project_id}")
        running = payload(f"JOB#{preview.get('deploymentJobId', '')}")
        keep.update(value for value in [metadata.get("versionId"), active.get("secretVersionId"), running.get("secretVersionId")] if value)
        stages = self.client.describe_secret(SecretId=metadata["secretArn"]).get("VersionIdsToStages", {})
        if not set(request.keepVersionIds).issubset(stages):
            raise ValueError("unknown retained secret version")
        for version, labels in stages.items():
            if version not in keep:
                for label in labels:
                    if label.startswith("lf-pin-"):
                        self.client.update_secret_version_stage(SecretId=metadata["secretArn"], VersionStage=label, RemoveFromVersionId=version)
        return {"projectId": project_id, "retainedVersionIds": sorted(keep)}
