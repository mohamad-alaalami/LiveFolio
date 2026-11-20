"""Admin-only reads from configured CloudWatch operational sources."""

import json
import math
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Literal

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import Response

from admin import router
from api_errors import error_event

aws_config = Config(connect_timeout=2, read_timeout=4, retries={"total_max_attempts": 1})
log_sources = {"platform": "MONITORING_PLATFORM_LOG_GROUP", "preview": "MONITORING_PREVIEW_OPERATIONS_LOG_GROUP"}


class ManagedClient:
    """boto3 clients are not context managers; this gives them the `with` form the readers use."""

    def __init__(self, client):
        self.client = client

    def __enter__(self):
        return self.client

    def __exit__(self, *exc):
        self.client.close()


def monitoring_client(service):
    return ManagedClient(boto3.client(service, region_name=os.environ["MONITORING_AWS_REGION"], config=aws_config))


def metric_query(key, namespace, name, dimension, value, period, statistic="Average"):
    return {
        "Id": key,
        "MetricStat": {
            "Metric": {"Namespace": namespace, "MetricName": name,
                       "Dimensions": [{"Name": dimension, "Value": value}]},
            "Period": period, "Stat": statistic,
        },
    }


@router.get("/monitoring/metrics")
def monitoring_metrics(response: Response):
    response.headers["Cache-Control"] = "no-store"
    instance = os.getenv("MONITORING_EC2_INSTANCE_ID")
    cluster = os.getenv("MONITORING_PREVIEW_CLUSTER_NAME")
    queries = []
    if instance:
        queries.extend([
            metric_query("platform_cpu", "AWS/EC2", "CPUUtilization", "InstanceId", instance, 300),
            metric_query("platform_health", "AWS/EC2", "StatusCheckFailed", "InstanceId", instance, 60, "Maximum"),
        ])
    if cluster:
        for key, name in [("preview_cpu", "CpuUtilized"), ("preview_memory", "MemoryUtilized"),
                          ("preview_tasks", "TaskCount")]:
            queries.append(metric_query(key, "ECS/ContainerInsights", name, "ClusterName", cluster, 60))
    if not queries or not os.getenv("MONITORING_AWS_REGION"):
        return {"state": "not_configured", "metrics": {}}

    end = datetime.now(timezone.utc)
    try:
        with monitoring_client("cloudwatch") as cloudwatch:
            result = cloudwatch.get_metric_data(
                MetricDataQueries=queries, StartTime=end - timedelta(minutes=15),
                EndTime=end, ScanBy="TimestampDescending",
            )
    except (BotoCoreError, ClientError):
        return {"state": "unavailable", "metrics": {}}

    metrics = {query["Id"]: None for query in queries}
    for series in result["MetricDataResults"]:
        if (series["Id"] in metrics and series["StatusCode"] == "Complete"
                and series.get("Values") and series.get("Timestamps")):
            value = series["Values"][0]
            if math.isfinite(value):
                metrics[series["Id"]] = {"value": value, "timestamp": series["Timestamps"][0]}
    return {"state": "available", "metrics": metrics}


def safe_error(event, expected_kind):
    try:
        message = json.loads(re.sub(r"^ERROR:\s*", "", event["message"].lstrip()))
    except (ValueError, TypeError):
        return None
    if not isinstance(message, dict) or message.get("level") != "ERROR":
        return None
    kind, request_id, status = (message.get(key) for key in ("event", "requestId", "status"))
    if kind != expected_kind:
        return None
    if not isinstance(request_id, str) or not re.fullmatch(r"[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", request_id):
        return None
    if type(status) is not int or not 500 <= status <= 599:
        return None
    route = message.get("route")
    if not isinstance(route, str) or not re.fullmatch(r"/[a-zA-Z0-9_/{}-]{0,159}", route):
        route = None
    return {"id": event["eventId"], "stream": event["logStreamName"], "timestamp": event["timestamp"],
            "event": kind, "requestId": request_id, "status": status, "route": route}


@router.get("/monitoring/logs")
def monitoring_logs(response: Response, source: Literal["platform", "preview"] = "platform"):
    response.headers["Cache-Control"] = "no-store"
    group = os.getenv(log_sources[source])
    if not group or not os.getenv("MONITORING_AWS_REGION"):
        return {"state": "not_configured", "events": [], "truncated": False}
    kind = error_event if source == "platform" else "livefolio_preview_error"
    end = int(datetime.now(timezone.utc).timestamp() * 1000)
    params = {"logGroupName": group, "startTime": end - 60 * 60 * 1000, "endTime": end,
              "startFromHead": False, "filterPattern": f'"{kind}"',
              "limit": 25, "unmask": False}
    entries = {}
    try:
        with monitoring_client("logs") as logs:
            for _ in range(3):
                page = logs.filter_log_events(**params)
                for raw in page["events"]:
                    event = safe_error(raw, kind)
                    if event:
                        entries[event["id"]] = event
                token = page.get("nextToken")
                if not token or len(entries) >= 25:
                    break
                params["nextToken"] = token
    except (BotoCoreError, ClientError):
        return {"state": "unavailable", "events": [], "truncated": False}
    events = sorted(entries.values(), key=lambda event: event["timestamp"], reverse=True)
    return {"state": "available", "events": events[:25], "truncated": bool(token) or len(events) > 25}
