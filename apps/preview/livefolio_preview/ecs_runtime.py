from hashlib import sha256
from typing import Any
import base64
import json
from .routing_proxy import PROXY_IMAGE, configuration, proxy_port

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
        family_prefix: str = "livefolio-dev-previews",
        definition_table: Any = None,
    ) -> None:
        if len(subnet_ids) < 2:
            raise ValueError("at least two public subnets are required")
        if memory not in {256: {512, 1024, 2048}, 512: {1024, 2048}, 1024: {2048}}.get(cpu, set()):
            raise ValueError("unsupported Fargate CPU/memory combination")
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
        self.family_prefix = family_prefix
        self.definition_table = definition_table
        self._definitions: dict[str, str] = {}

    def start(self, spec: RuntimeLaunchSpec) -> RuntimeTask:
        started_by = "lf-" + sha256(spec.requestId.encode()).hexdigest()[:32]
        existing = self.client.list_tasks(cluster=self.cluster_arn, startedBy=started_by).get("taskArns", [])
        if existing:
            response = self.client.describe_tasks(cluster=self.cluster_arn, tasks=existing)
            running = [task for task in response.get("tasks", []) if task.get("lastStatus") != "STOPPED"]
            if running:
                return self._task(spec.projectId, running[0])
        container_name = "preview"
        family = f"{self.family_prefix}-{spec.projectId}"[:255]
        configuration_hash = sha256(json.dumps({
            "spec": spec.model_dump(mode="json", exclude={"requestId", "previewSessionId"}),
            "executionRole": spec.executionRoleArn or self.execution_role_arn,
            "proxyImage": PROXY_IMAGE, "cpu": self.cpu, "memory": self.memory,
        }, sort_keys=True).encode()).hexdigest()
        definition_arguments = dict(
            family=family,
            networkMode="awsvpc",
            requiresCompatibilities=["FARGATE"],
            cpu=str(self.cpu),
            memory=str(self.memory),
            executionRoleArn=spec.executionRoleArn or self.execution_role_arn,
            containerDefinitions=[
                {
                    "name": container_name,
                    "image": spec.imageUri,
                    "essential": True,
                    "dockerLabels": {"com.livefolio.configuration": configuration_hash},
                    "linuxParameters": {"capabilities": {"drop": ["ALL"]}},
                    "secrets": [
                        {"name": name, "valueFrom": f"{spec.secretArn}:{name}::{spec.secretVersionId}"}
                        for name in spec.secretNames
                    ],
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
                },
                {
                    "name": "routing-proxy", "image": PROXY_IMAGE, "essential": True,
                    "user": "101", "linuxParameters": {"capabilities": {"drop": ["ALL"]}},
                    "portMappings": [{"containerPort": proxy_port(spec.containerPort), "protocol": "tcp"}],
                    "entryPoint": ["/bin/sh", "-c"],
                    "command": ["echo " + base64.b64encode(configuration(spec.containerPort).encode()).decode() + " | base64 -d > /tmp/livefolio-nginx.conf && exec nginx -c /tmp/livefolio-nginx.conf -g 'daemon off;'"],
                    "logConfiguration": {"logDriver": "awslogs", "options": {
                        "awslogs-group": self.log_group, "awslogs-region": self.aws_region,
                        "awslogs-stream-prefix": f"proxy/{spec.projectId}"}},
                }
            ],
            tags=[
                {"key": "PortfolioId", "value": spec.portfolioId},
                {"key": "ProjectId", "value": spec.projectId},
                {"key": "PreviewSessionId", "value": spec.previewSessionId},
            ],
        )
        # DescribeTaskDefinition requires account-wide read permission in AWS.
        # Retain only our registered ARN in preview state instead of granting it.
        cache_key = f"DEFINITION#{family}#{configuration_hash}"
        task_definition_arn = self._definitions.get(cache_key)
        if self.definition_table is not None:
            cached = self.definition_table.get_item(Key={"entityKey": cache_key}, ConsistentRead=True).get("Item", {})
            task_definition_arn = cached.get("taskDefinitionArn")
        if task_definition_arn is None:
            definition = self.client.register_task_definition(**definition_arguments)["taskDefinition"]
            task_definition_arn = definition["taskDefinitionArn"]
            if self.definition_table is not None:
                self.definition_table.put_item(Item={"entityKey": cache_key,
                    "entityType": "TASK_DEFINITION_CACHE", "taskDefinitionArn": task_definition_arn})
            self._definitions[cache_key] = task_definition_arn
        response = self.client.run_task(
            cluster=self.cluster_arn,
            taskDefinition=task_definition_arn,
            launchType="FARGATE",
            platformVersion="LATEST",
            count=1,
            startedBy=started_by,
            clientToken=sha256(spec.previewSessionId.encode()).hexdigest(),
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
