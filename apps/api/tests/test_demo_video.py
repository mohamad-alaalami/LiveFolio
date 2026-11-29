from copy import deepcopy
from uuid import uuid4

import pytest
from fastapi import HTTPException
import demo_video as video

PLAN = {"language": "en-US", "steps": [
    {"action": "click", "target": {"role": "button", "name": "Add task"}, "narration": "The board keeps work organized."},
    {"action": "type", "target": {"role": "textbox", "name": "Title"}, "value": "Demo", "narration": "Add a task for the team."}]}


def test_owner_can_edit_narration_values_reorder_and_delete():
    plan = deepcopy(PLAN)
    plan["steps"].reverse()
    plan["steps"][0].update(value="New task", narration="A new task joins the board.")
    assert video.validated_edits(plan, PLAN, {}, "en-US") == plan
    plan["steps"].pop()
    assert video.validated_edits(plan, PLAN, {}, "en-US") == plan


@pytest.mark.parametrize("change", [
    lambda p: p["steps"][0]["target"].update(name="Delete everything"),
    lambda p: p["steps"].append(p["steps"][0]),
    lambda p: p.update(language="ar-AE"),
    lambda p: p["steps"][0].update(action="goto", path="https://example.com"),
    lambda p: p["steps"][0].update(narration="word " * 160),
    lambda p: p["steps"][0].update(narration=""),
])
def test_owner_cannot_inject_actions_or_overlong_narration(change):
    plan = deepcopy(PLAN); change(plan)
    with pytest.raises(HTTPException):
        video.validated_edits(plan, PLAN, {}, "en-US")


def test_credentials_are_rejected_case_insensitively_in_all_fields():
    plan = deepcopy(PLAN)
    plan["steps"][1]["value"] = "DEMO@example.test"
    with pytest.raises(HTTPException):
        video.validated_edits(plan, PLAN, {"demoUsername": "demo@example.test"}, "en-US")


def test_cross_owner_job_lookup_is_scoped():
    class DB:
        def execute(self, query, args):
            assert "portfolio_id=%s AND project_id=%s" in query
            assert args == (job, portfolio, project)
            return self
        def fetchone(self): return None
    job, portfolio, project = uuid4(), uuid4(), uuid4()
    with pytest.raises(HTTPException) as error:
        video.own_job(DB(), portfolio, project, job)
    assert error.value.status_code == 404


def test_limits_reserve_inflight_films_and_count_failed_attempts():
    class DB:
        def execute(self, query, args): return self
        def fetchone(self): return (1, 7, 5, 9, 1, 2)
    assert video.counts(DB(), uuid4(), uuid4()) == {
        "projectRemaining": 1, "accountRemaining": 1, "runsRemaining": 1, "plansRemaining": 1}
