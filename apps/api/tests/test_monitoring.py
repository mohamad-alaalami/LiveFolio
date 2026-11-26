import json
import logging
from datetime import datetime, timezone

from botocore.exceptions import ClientError
from fastapi import HTTPException
from fastapi.testclient import TestClient

from authorization import Identity
from main import create_app


class Verifier:
    def verify(self, token):
        return Identity("https://example.test", token, token == "admin")


headers = {"Authorization": "Bearer admin"}
base = "/api/admin/monitoring"


def test_monitoring_uses_only_configured_sources_and_admin_access(monkeypatch):
    monkeypatch.delenv("MONITORING_AWS_REGION", raising=False)
    client = TestClient(create_app(Verifier()))
    assert client.get(base + "/metrics").status_code == 401
    assert client.get(base + "/logs", headers={"Authorization": "Bearer developer"}).status_code == 403
    assert client.get(base + "/logs?source=other", headers=headers).status_code == 422
    assert client.get(base + "/metrics", headers=headers).json() == {"state": "not_configured", "metrics": {}}
    assert client.get(base + "/logs", headers=headers).json()["state"] == "not_configured"


def test_cloudwatch_metrics_preserve_zero_and_distinguish_missing_data(monkeypatch):
    monkeypatch.setenv("MONITORING_AWS_REGION", "us-east-1")
    monkeypatch.setenv("MONITORING_EC2_INSTANCE_ID", "i-example")
    monkeypatch.setenv("MONITORING_PREVIEW_CLUSTER_NAME", "preview")
    timestamp = datetime.now(timezone.utc)

    class CloudWatch:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get_metric_data(self, **params):
            queries = {query["Id"]: query["MetricStat"] for query in params["MetricDataQueries"]}
            assert queries["platform_health"]["Stat"] == "Maximum"
            assert queries["platform_health"]["Metric"]["Dimensions"] == [{"Name": "InstanceId", "Value": "i-example"}]
            assert queries["preview_tasks"]["Metric"]["Dimensions"] == [{"Name": "ClusterName", "Value": "preview"}]
            assert params["ScanBy"] == "TimestampDescending"
            return {"MetricDataResults": [
                {"Id": "platform_health", "StatusCode": "Complete", "Values": [0], "Timestamps": [timestamp]},
                {"Id": "platform_cpu", "StatusCode": "Complete", "Values": [15], "Timestamps": [timestamp]},
                {"Id": "preview_memory", "StatusCode": "PartialData", "Values": [80], "Timestamps": [timestamp]},
            ]}

    monkeypatch.setattr("monitoring.monitoring_client", lambda service: CloudWatch())
    result = TestClient(create_app(Verifier())).get(base + "/metrics", headers=headers)
    assert result.headers["Cache-Control"] == "no-store"
    payload = result.json()
    assert payload["state"] == "available"
    assert payload["metrics"]["platform_health"]["value"] == 0
    assert payload["metrics"]["platform_cpu"]["value"] == 15
    assert payload["metrics"]["preview_memory"] is None
    assert payload["metrics"]["preview_tasks"] is None


def test_error_header_matches_cloudwatch_event_and_private_fields_stay_out(monkeypatch, caplog):
    monkeypatch.setenv("MONITORING_AWS_REGION", "us-east-1")
    monkeypatch.setenv("MONITORING_PLATFORM_LOG_GROUP", "platform-operations")
    app = create_app(Verifier())

    @app.get("/test/{value}")
    def fail(value: str):
        if value == "expected":
            raise HTTPException(503)
        raise RuntimeError("private exception message")

    client = TestClient(app, raise_server_exceptions=False)
    emitted = []
    with caplog.at_level(logging.ERROR, logger="uvicorn.error"):
        for suffix, status in [("expected", 503), ("hidden-input", 500)]:
            failure = client.get("/test/" + suffix)
            assert failure.status_code == status
            emitted.append(failure.headers["X-Request-ID"])
    messages = [json.loads(line.message) for line in caplog.records
                if "livefolio_request_error" in line.message]
    assert [item["requestId"] for item in messages] == emitted
    assert all(item["route"] == "/test/{value}" for item in messages)

    class CloudWatchLogs:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def filter_log_events(self, **params):
            assert params["logGroupName"] == "platform-operations"
            assert params["unmask"] is False and params["startFromHead"] is False
            if "nextToken" not in params:
                return {"events": [], "nextToken": "next-page"}
            assert params["nextToken"] == "next-page"
            return {"events": [
                {"eventId": str(i), "timestamp": i, "logStreamName": "backend", "message": "ERROR: " +
                 json.dumps(message | {"extra": "private-value"})}
                for i, message in enumerate(messages)
            ] + [
                {"eventId": "raw", "logStreamName": "backend", "timestamp": 4, "message": "private-value"}
            ]}

    monkeypatch.setattr("monitoring.monitoring_client", lambda service: CloudWatchLogs())
    response = client.get(base + "/logs", headers=headers)
    assert response.headers["Cache-Control"] == "no-store"
    assert [event["requestId"] for event in response.json()["events"]] == emitted[::-1]
    assert response.json()["events"][0]["route"] == "/test/{value}"
    assert "private-value" not in response.text and "hidden-input" not in response.text


def test_cloudwatch_permissions_failure_returns_unavailable(monkeypatch):
    monkeypatch.setenv("MONITORING_AWS_REGION", "us-east-1")
    monkeypatch.setenv("MONITORING_EC2_INSTANCE_ID", "i-example")
    monkeypatch.setenv("MONITORING_PLATFORM_LOG_GROUP", "platform")

    def fail(service):
        raise ClientError({"Error": {"Code": "AccessDeniedException", "Message": "private"}}, service)

    monkeypatch.setattr("monitoring.monitoring_client", fail)
    client = TestClient(create_app(Verifier()))
    for path in ("/logs", "/metrics"):
        response = client.get(base + path, headers=headers)
        assert response.status_code == 200
        assert response.json()["state"] == "unavailable"
        assert "private" not in response.text


def test_real_boto3_clients_work_in_the_with_form_the_readers_use(monkeypatch):
    # Real boto3 clients are not context managers. This failed in production with a 500 while
    # the fakes used elsewhere in this file hid it. No network call is made here.
    import monitoring

    monkeypatch.setenv("MONITORING_AWS_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    for service, method in (("logs", "filter_log_events"), ("cloudwatch", "get_metric_data")):
        with monitoring.monitoring_client(service) as client:
            assert callable(getattr(client, method))
