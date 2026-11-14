import json
import os

from .adapters import DynamoDeploymentStore, SqsDeploymentQueue, SsmRuntimePolicyStore
from .ecs_runtime import EcsPreviewRuntime
from .models import PreviewSlot
from .service import PreviewService
from .slots import DynamoSlotAllocator


def create_service() -> PreviewService:
    backend = os.getenv("LIVEFOLIO_PREVIEW_BACKEND", "memory").lower()
    if backend == "memory":
        return PreviewService()
    if backend != "aws":
        raise RuntimeError("LIVEFOLIO_PREVIEW_BACKEND must be 'memory' or 'aws'")

    table_name = _required("LIVEFOLIO_PREVIEW_TABLE")
    queue_url = _required("LIVEFOLIO_DEPLOYMENT_QUEUE_URL")
    policy_parameter = _required("LIVEFOLIO_RUNTIME_POLICY_PARAMETER")
    import boto3

    table = boto3.resource("dynamodb").Table(table_name)
    queue = SqsDeploymentQueue(boto3.client("sqs"), queue_url)
    policy_store = SsmRuntimePolicyStore(boto3.client("ssm"), policy_parameter)
    runtime = EcsPreviewRuntime(
        boto3.client("ecs"),
        cluster_arn=_required("LIVEFOLIO_ECS_CLUSTER_ARN"),
        subnet_ids=[item.strip() for item in _required("LIVEFOLIO_PUBLIC_SUBNET_IDS").split(",")],
        security_group_id=_required("LIVEFOLIO_PREVIEW_SECURITY_GROUP_ID"),
        execution_role_arn=_required("LIVEFOLIO_TASK_EXECUTION_ROLE_ARN"),
        task_role_arn=_required("LIVEFOLIO_TASK_ROLE_ARN"),
        log_group=_required("LIVEFOLIO_TASK_LOG_GROUP"),
        aws_region=_required("AWS_REGION"),
    )
    slots = [
        PreviewSlot(slotId=item["slot_id"], distributionDomain=item["domain"])
        for item in json.loads(_required("LIVEFOLIO_PREVIEW_SLOTS_JSON"))
    ]
    slot_allocator = DynamoSlotAllocator(table, slots)
    return PreviewService(
        store=DynamoDeploymentStore(table),
        queue=queue,
        policy_store=policy_store,
        runtime=runtime,
        slot_allocator=slot_allocator,
    )


def _required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"{name} is required when LIVEFOLIO_PREVIEW_BACKEND=aws")
    return value
