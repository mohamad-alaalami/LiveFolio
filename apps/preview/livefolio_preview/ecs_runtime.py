from hashlib import sha256
from typing import Any

from .models import RuntimeLaunchSpec, RuntimeTask


class EcsPreviewRuntime:
    """Thin ECS/Fargate adapter; policy and authorization stay in PreviewService."""

    def __init__(
        self,
        client: Any,
        *,
        cluster_arn: str,
        subnet_ids: list[str],
        security_group_id: str,
        execution_role_arn: str,
        task_role_arn: str,
        log_group: str,
        aws_region: str,
        cpu: int = 256,
        memory: int = 512,
    ) -> None:
        if len(subnet_ids) < 2:
            raise ValueError("at least two public subnets are required")
        self.client = client
        self.cluster_arn = cluster_arn
        self.subnet_ids = subnet_ids
        self.security_group_id = security_group_id
        self.execution_role_arn = execution_role_arn
        self.task_role_arn = task_role_arn
        self.log_group = log_group
        self.aws_region = aws_region
        self.cpu = cpu
        self.memory = memory

    def start(self, spec: RuntimeLaunchSpec) -> RuntimeTask:
        container_name = "preview"
        definition = self.client.register_task_definition(
            family=f"livefolio-{spec.projectId}"[:255],
            networkMode="awsvpc",
            requiresCompatibilities=["FARGATE"],
            cpu=str(self.cpu),
            memory=str(self.memory),
            executionRoleArn=self.execution_role_arn,
            taskRoleArn=self.task_role_arn,
            containerDefinitions=[
                {
                    "name": container_name,
                    "image": spec.imageUri,
                    "essential": True,
                    "portMappings": [
                        {
                            "name": "http",
                            "containerPort": spec.containerPort,
                            "protocol": "tcp",
                            "appProtocol": "http",
                        }
                    ],
                    "environment": [
                        {"name": name, "value": value}
                        for name, value in sorted(spec.environmentVariables.items())
                    ],
                    "logConfiguration": {
                        "logDriver": "awslogs",
                        "options": {
                            "awslogs-group": self.log_group,
                            "awslogs-region": self.aws_region,
                            "awslogs-stream-prefix": f"project/{spec.projectId}",
                        },
                    },
                }
            ],
            tags=[
                {"key": "PortfolioId", "value": spec.portfolioId},
                {"key": "ProjectId", "value": spec.projectId},
                {"key": "PreviewSessionId", "value": spec.previewSessionId},
            ],
        )["taskDefinition"]
        task_definition_arn = definition["taskDefinitionArn"]
        response = self.client.run_task(
            cluster=self.cluster_arn,
            taskDefinition=task_definition_arn,
            launchType="FARGATE",
            platformVersion="LATEST",
            count=1,
            startedBy="lf-" + sha256(spec.requestId.encode()).hexdigest()[:32],
            enableECSManagedTags=True,
            propagateTags="TASK_DEFINITION",
            networkConfiguration={
                "awsvpcConfiguration": {
                    "subnets": self.subnet_ids,
                    "securityGroups": [self.security_group_id],
                    "assignPublicIp": "ENABLED",
                }
            },
            tags=[
                {"key": "PortfolioId", "value": spec.portfolioId},
                {"key": "ProjectId", "value": spec.projectId},
                {"key": "PreviewSessionId", "value": spec.previewSessionId},
            ],
        )
        failures = response.get("failures", [])
        if failures:
            reason = failures[0].get("reason", "unknown ECS failure")
            raise RuntimeError(f"ECS failed to start preview: {reason}")
        tasks = response.get("tasks", [])
        if not tasks:
            raise RuntimeError("ECS returned no task and no failure")
        return self._task(spec.projectId, tasks[0])

    def describe(self, project_id: str, task_arn: str) -> RuntimeTask:
        response = self.client.describe_tasks(cluster=self.cluster_arn, tasks=[task_arn])
        failures = response.get("failures", [])
        if failures or not response.get("tasks"):
            raise LookupError("ECS preview task not found")
        return self._task(project_id, response["tasks"][0])

    def stop(self, project_id: str, task_arn: str, reason: str) -> RuntimeTask:
        response = self.client.stop_task(
            cluster=self.cluster_arn,
            task=task_arn,
            reason=reason[:255],
        )
        return self._task(project_id, response["task"])

    @staticmethod
    def _task(project_id: str, task: dict[str, Any]) -> RuntimeTask:
        return RuntimeTask(
            projectId=project_id,
            taskArn=task["taskArn"],
            taskDefinitionArn=task.get("taskDefinitionArn"),
            lastStatus=task.get("lastStatus", "UNKNOWN"),
            desiredStatus=task.get("desiredStatus"),
            stoppedReason=task.get("stoppedReason"),
        )
