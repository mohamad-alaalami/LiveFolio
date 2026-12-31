import json
from pathlib import Path
from unittest.mock import MagicMock

import psycopg
from fastapi.testclient import TestClient

from main import app


contract_file = Path(__file__).resolve().parents[3] / "packages/contracts/health.json"
contract = json.loads(contract_file.read_text(encoding="utf-8"))
client = TestClient(app)


def test_public_health_matches_contract_without_credentials():
    response = client.request(contract["method"], contract["path"])
    assert response.status_code == contract["status"]
    assert response.json() == contract["body"]


def test_health_rejects_unsupported_method():
    assert client.post(contract["path"]).status_code == 405


def test_unregistered_routes_return_not_found():
    assert client.get("/unregistered").status_code == 404


def test_readiness_checks_database_without_credentials(monkeypatch):
    connection = MagicMock()
    monkeypatch.setattr("main.connect_database", lambda: connection)
    response = client.get("/api/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["Cache-Control"] == "no-store"
    connection.__enter__.return_value.execute.assert_called_once_with("SELECT 1")
    connection.__exit__.assert_called_once()


def test_readiness_failure_does_not_change_liveness_or_expose_details(monkeypatch):
    def unavailable():
        raise psycopg.OperationalError("sensitive database details")

    monkeypatch.setattr("main.connect_database", unavailable)
    response = client.get("/api/ready")
    assert response.status_code == 503
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["error"]["code"] == "service_unavailable"
    assert "sensitive database details" not in response.text
    assert client.get("/health").json() == {"status": "ok"}
