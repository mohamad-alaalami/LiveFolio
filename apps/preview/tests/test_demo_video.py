import io
import json
from copy import deepcopy

import pytest
from pydantic import ValidationError
from livefolio_preview.demo_video_contract import Plan, VOICES, reject_credentials
from livefolio_preview import demo_video_worker as worker
from livefolio_preview import demo_videos as jobs


@pytest.mark.parametrize("path", ["//evil.test", "/\\evil.test", "https://evil.test", "javascript:alert(1)"])
def test_plan_rejects_external_navigation(path):
    with pytest.raises(ValidationError):
        Plan(language="en-US", steps=[{"action": "goto", "path": path, "narration": "Open the report."}])


def test_supported_languages_and_sensitive_text():
    assert len(VOICES) == 8 and VOICES["fr-FR"] == "Lea"
    with pytest.raises(ValueError):
        reject_credentials({"narration": "Use SECRET"}, {"password": "secret"})


def test_prompt_drops_unknown_targets(monkeypatch):
    storage = {"scout.json": {"elements": [{"role": "button", "name": "Add"}], "paths": []}}
    plan = {"language": "en-US", "steps": [{"action": "click", "target": {"role": "button", "name": "Add"}, "narration": "The task board gives the whole team a clear way to organize current work and keep every next action visible in one place."} for _ in range(4)]}
    plan["steps"].append({"action": "click", "target": {"role": "button", "name": "Invented"}, "narration": "Invented feature."})
    class Fake:
        def get_object(self, **kw): return {"Body": io.BytesIO(b"png")}
        def converse(self, **kw):
            assert kw["modelId"] == worker.PLAN_MODEL
            if kw["system"][0]["text"] == worker.SYSTEM:
                assert kw["messages"][0]["content"][1]["image"]["format"] == "png"
            return {"output": {"message": {"content": [{"text": json.dumps(plan)}]}}}
    monkeypatch.setenv("DEMO_VIDEO_BUCKET", "drafts")
    monkeypatch.setattr(worker, "client", lambda _: Fake())
    monkeypatch.setattr(worker, "get", lambda job, name: storage.get(name))
    monkeypatch.setattr(worker, "put", lambda job, name, value: storage.update({name: value}))
    worker.draft("plan-"+"a"*32, {"language": "en-US", "readme": "Task board", "description": "Tasks"})
    assert len(storage["plan.json"]["steps"]) == 4
    assert storage["result.json"]["state"] == "READY"


def test_credentials_only_enter_execution_input_not_s3(monkeypatch):
    saved, calls = {}, []
    monkeypatch.setattr(jobs, "get", lambda job, name: saved.get(name))
    monkeypatch.setattr(jobs, "put", lambda job, name, value: saved.update({name: deepcopy(value)}))
    monkeypatch.setenv("DEMO_VIDEO_PLAN_ARN", "arn:aws:states:us-east-1:123:stateMachine:plan")
    class Fake:
        def start_execution(self, **kw): calls.append(kw)
    monkeypatch.setattr(jobs, "client", lambda _: Fake())
    body = jobs.JobRequest(requestId="request", portfolioId="portfolio", projectId="project", deploymentJobId="deploy", login={"username": "demo@example.test", "password": "private-demo"})
    first = jobs.start("plan", body)
    assert first == jobs.start("plan", body)
    assert "private-demo" not in json.dumps(saved)
    assert json.loads(calls[0]["input"])["login"]["password"] == "private-demo"


def test_disabled_preview_never_starts_or_stops(monkeypatch):
    from livefolio_preview import factory
    class Fake:
        def get_policy(self):
            return type("Policy", (), {"activationMode": "DISABLED"})()
    monkeypatch.setattr(factory, "create_service", lambda: Fake())
    with pytest.raises(ValueError, match="disabled"):
        worker.ensure_preview("plan-"+"a"*32, {})


def test_plan_parsing_tidies_targets_limits_scrolls_and_flags_commands():
    scout = {"elements": [{"role": "button", "name": "Add task"}], "paths": [], "loggedIn": False}
    line = "The board keeps every task in one shared place, so the whole team always knows what comes next."
    reply = {"language": "fr-FR", "steps": [
        {"action": "click", "target": {"role": "button", "name": "Add task", "tag": "button"}, "narration": line},
        {"action": "scroll", "target": {}, "narration": line},
        {"action": "scroll", "narration": line},
        {"action": "login", "narration": line},
        {"action": "click", "target": {"role": "button", "name": "Add task"}, "narration": line},
        {"action": "click", "target": {"role": "button", "name": "Add task"}, "narration": "Click the Add task button now."}]}
    plan, problem = worker.parse_plan(json.dumps(reply), scout, "en-US")
    assert plan.language == "en-US" and [s.action for s in plan.steps] == ["click", "scroll", "click", "click"]
    assert plan.steps[0].target.model_dump() == {"role": "button", "name": "Add task"} and plan.steps[1].target is None
    assert "never tell them" in problem


def test_polish_rewrites_narration_only_when_the_reply_is_safe(monkeypatch):
    draft = worker.Plan.model_validate({"language": "en-US", "steps": [
        {"action": "scroll", "narration": "Tasks shown."}, {"action": "scroll", "narration": "More tasks."}]})
    good = ["Every task sits in a clear column, so the team sees what is planned, moving and done at a glance.",
            "The weekly focus keeps attention on current work while the rest of the board waits its turn."]
    for reply, expected in ((good, good), (["Click here to add a task to the board for the team today."] * 2, None),
                            ([{"x": 1}, {"y": 2}], None), (good[:1], None)):
        class Fake:
            def converse(self, **kw):
                return {"output": {"message": {"content": [{"text": json.dumps(reply)}]}}}
        monkeypatch.setattr(worker, "client", lambda _: Fake())
        result = worker.polish(draft, {"readme": ""}, {"headings": []})
        assert [s.narration for s in result.steps] == (expected or ["Tasks shown.", "More tasks."])
        assert [s.action for s in result.steps] == ["scroll", "scroll"]
