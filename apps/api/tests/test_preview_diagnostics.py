"""Admin diagnostics for live-project previews: access, scoping, redaction and limits."""

import pytest
from fastapi.testclient import TestClient

import preview_diagnostics as diagnostics
from authorization import Identity
from main import create_app

PROJECT = "11111111-2222-3333-4444-555555555555"
base = "/api/admin/monitoring"


class Verifier:
    def verify(self, token):
        return Identity("https://example.test", token, token == "admin")


def test_only_administrators_reach_the_routes_and_no_log_is_read_for_anyone_else(monkeypatch):
    monkeypatch.setenv("MONITORING_AWS_REGION", "us-east-1")
    monkeypatch.setenv(diagnostics.TASK_LOG_GROUP, "/livefolio/dev/preview-tasks")
    reads = []
    monkeypatch.setattr(diagnostics, "monitoring_client", lambda service: reads.append(service))
    client = TestClient(create_app(Verifier()))
    for path in (f"/projects/{PROJECT}/logs", "/projects"):
        assert client.get(base + path).status_code == 401
        assert client.get(base + path, headers={"Authorization": "Bearer developer"}).status_code == 403
    assert reads == []  # CloudWatch is never touched before the administrator check passes


@pytest.mark.parametrize("raw, forbidden", [
    ("password=hunter2 user=ada", "hunter2"),
    ('{"api_key": "abcd1234efgh"}', "abcd1234efgh"),
    ("Authorization: Bearer abc.def.ghi-123", "abc.def.ghi-123"),
    ("DATABASE_URL=postgres://ada:s3cretpw@db:5432/app", "s3cretpw"),
    ("key AKIAABCDEFGHIJKLMNOP leaked", "AKIAABCDEFGHIJKLMNOP"),
    ("jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJhZGEifQ.c2lnbmF0dXJl", "eyJhbGciOiJIUzI1NiJ9"),
    ("sha " + "a1b2c3d4" * 6, "a1b2c3d4a1b2c3d4"),
    ("-----BEGIN RSA PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n-----END RSA PRIVATE KEY-----", "MIIEvQ"),
    ("SECRET_TOKEN: 'quoted value here'", "quoted value here"),
    ("\x1b[31mcolored password=hidden\x1b[0m", "hidden"),
])
def test_likely_secrets_are_redacted(raw, forbidden):
    cleaned = diagnostics.redact(raw)
    assert forbidden not in cleaned
    assert "redacted" in cleaned


def test_ordinary_diagnostic_text_survives_and_is_bounded():
    assert diagnostics.redact("Listening on port 8000") == "Listening on port 8000"
    assert diagnostics.redact("GET /health 200 3ms") == "GET /health 200 3ms"
    long = diagnostics.redact("x " * 1000)
    assert len(long) <= diagnostics.MAX_LINE_CHARS + 1 and long.endswith("…")
    assert "\x00" not in diagnostics.redact("a\x00b")


def test_stream_names_show_the_task_kind_and_a_short_task_id_only():
    assert diagnostics.stream_label(f"project/{PROJECT}/preview/2ac9f029ecaa4a30bf5a503790d30846") == "preview/90d30846"
    assert diagnostics.stream_label("odd") == "stream"


def test_requests_are_rate_limited_per_process():
    diagnostics._calls.clear()
    assert all(diagnostics.allow_request(now=100.0) for _ in range(diagnostics.MAX_REQUESTS_PER_MINUTE))
    assert not diagnostics.allow_request(now=101.0)
    assert diagnostics.allow_request(now=161.0)  # the window slides
    diagnostics._calls.clear()
