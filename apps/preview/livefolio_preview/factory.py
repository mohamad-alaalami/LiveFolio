import os

from .adapters import DynamoDeploymentStore, SqsDeploymentQueue
from .service import PreviewService


def create_service() -> PreviewService:
    backend = os.getenv("LIVEFOLIO_PREVIEW_BACKEND", "memory").lower()
    if backend == "memory":
        return PreviewService()
    if backend != "aws":
        raise RuntimeError("LIVEFOLIO_PREVIEW_BACKEND must be 'memory' or 'aws'")

    table_name = _required("LIVEFOLIO_PREVIEW_TABLE")
    queue_url = _required("LIVEFOLIO_DEPLOYMENT_QUEUE_URL")
    import boto3

    table = boto3.resource("dynamodb").Table(table_name)
    queue = SqsDeploymentQueue(boto3.client("sqs"), queue_url)
    return PreviewService(store=DynamoDeploymentStore(table), queue=queue)


def _required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"{name} is required when LIVEFOLIO_PREVIEW_BACKEND=aws")
    return value
