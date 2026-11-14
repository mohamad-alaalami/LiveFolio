import json
from pathlib import Path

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
