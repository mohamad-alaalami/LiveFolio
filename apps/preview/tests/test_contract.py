import json
import re
from pathlib import Path
from livefolio_preview.api import app

ROOT = Path(__file__).resolve().parents[3]


def test_documented_schema_matches_the_running_adapter():
    saved = json.loads((ROOT / "docs/contracts/preview-runtime.openapi.json").read_text())
    assert saved == app.openapi()
    secret_value = next(iter(saved["components"]["schemas"]["SecretUpdate"]["properties"]["values"]["patternProperties"].values()))
    assert secret_value["writeOnly"] is True


def test_gateway_route_inventory_covers_every_control_operation():
    text = (ROOT / "infrastructure/previews/api.tf").read_text()
    normalize = lambda path: re.sub(r"\{[^}]+\}", "{}", path)
    gateway = {(method, normalize(path)) for method, path in re.findall(r'"(GET|POST|PUT|DELETE) (/v1[^" ]+)"', text)}
    adapter = {(method, normalize(route.path)) for route in app.routes if route.path.startswith("/v1/") for method in route.methods}
    assert gateway == adapter
