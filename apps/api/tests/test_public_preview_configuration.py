from uuid import uuid4

import pytest
from fastapi import Response

import public_previews as previews
from admin import RuntimePolicy


@pytest.mark.parametrize("mode,n,limit,expected", [
    ("PREWARM_ALL", 3, 2, ["a", "b"]),
    ("PREWARM_FIRST_N", 1, 2, ["a"]),
    ("PREWARM_FIRST_N", 5, 2, ["a", "b"]),
    ("MANUAL", 3, 2, []),
    ("DISABLED", 3, 2, []),
])
def test_public_configuration_respects_prewarm_limit_without_starting_projects(monkeypatch, mode, n, limit, expected):
    owner = uuid4()
    monkeypatch.setattr(previews, "published_portfolio", lambda *_: (owner, {}))
    monkeypatch.setattr(previews, "published_live_projects", lambda *_: ["a", "b", "c"])
    policy = RuntimePolicy(activationMode=mode, prewarmProjectCount=n,
        maxRunningContainersPerPortfolio=limit, allowActiveOverflow=True,
        idleTimeoutMinutes=10, replacementPolicy="INACTIVE_LRU", heartbeatIntervalSeconds=30,
        sessionExpirationSeconds=90, startupTimeoutSeconds=180)
    calls = []
    def request(model, method, path):
        calls.append((method, path))
        return policy
    monkeypatch.setattr(previews, "private_response", request)
    response = Response()
    assert previews.configuration("owner", object(), response) == {
        "activationMode": mode, "autoStartProjectIds": expected,
    }
    assert calls == [("GET", "/v1/runtime-policy")]
    assert "no-store" in response.headers["Cache-Control"]
