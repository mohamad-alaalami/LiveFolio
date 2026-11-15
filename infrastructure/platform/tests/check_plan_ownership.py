"""Fail a platform Terraform plan that would touch preview-workstream resources.

Usage:
    terraform show -json tfplan > plan.json
    python infrastructure/platform/tests/check_plan_ownership.py plan.json

A resource change is rejected when, before or after the change:
  * its tags mark it as Workstream = previews (case-insensitive; the preview
    stack uses "Previews"), or
  * any of its top-level string attributes matches the preview naming pattern
    (livefolio-<env>-previews-..., an SSM path /livefolio/<env>/previews/...,
    or a log group /livefolio/<env>/preview...).

The plan is also rejected if the configuration declares a terraform_remote_state
data source pointing at preview state, or any import of a preview resource
(imports appear as resource changes and are covered by the rules above).

Only the Python standard library is used so this runs anywhere Terraform does.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any, Iterable

PREVIEW_WORKSTREAM = "previews"
PREVIEW_NAME_RE = re.compile(r"(^|[:/])livefolio-[a-z0-9]+-previews(-|$)", re.IGNORECASE)
PREVIEW_SSM_RE = re.compile(r"(^|parameter)/livefolio/[a-z0-9]+/previews(/|$)", re.IGNORECASE)
# The preview stack's CodeBuild log group is /livefolio/<env>/preview-builds.
PREVIEW_LOG_GROUP_RE = re.compile(r"(^|log-group:)/livefolio/[a-z0-9]+/preview", re.IGNORECASE)
PREVIEW_STATE_KEY_RE = re.compile(r"(^|[/\"])previews/", re.IGNORECASE)
IGNORED_ACTIONS = ({"no-op"}, {"read"})


def _tag_workstreams(values: dict[str, Any] | None) -> Iterable[str]:
    if not values:
        return
    for field in ("tags", "tags_all"):
        tags = values.get(field)
        if isinstance(tags, dict) and "Workstream" in tags:
            yield str(tags["Workstream"])


def _preview_named(values: dict[str, Any] | None) -> list[str]:
    if not values:
        return []
    hits = []
    for key, value in values.items():
        if isinstance(value, str) and (
            PREVIEW_NAME_RE.search(value)
            or PREVIEW_SSM_RE.search(value)
            or PREVIEW_LOG_GROUP_RE.search(value)
        ):
            hits.append(f"{key}={value}")
    return hits


def _resource_change_violations(change: dict[str, Any]) -> list[str]:
    actions = set(change.get("change", {}).get("actions", []))
    importing = bool(change.get("change", {}).get("importing"))
    if actions in IGNORED_ACTIONS and not importing:
        return []

    address = change.get("address", "<unknown>")
    detail = change.get("change", {})
    problems = []
    for side in ("before", "after"):
        values = detail.get(side)
        if not isinstance(values, dict):
            continue
        for workstream in _tag_workstreams(values):
            if workstream.lower() == PREVIEW_WORKSTREAM:
                problems.append(
                    f"{address}: {side} state is tagged Workstream={workstream}"
                )
        for hit in _preview_named(values):
            problems.append(f"{address}: {side} {hit} matches the preview naming pattern")
    return problems


def _module_resources(module: dict[str, Any]) -> Iterable[dict[str, Any]]:
    yield from module.get("resources", [])
    for call in module.get("module_calls", {}).values():
        yield from _module_resources(call.get("module", {}))


def _remote_state_violations(plan: dict[str, Any]) -> list[str]:
    root = plan.get("configuration", {}).get("root_module", {})
    problems = []
    for resource in _module_resources(root):
        if resource.get("type") != "terraform_remote_state":
            continue
        config = json.dumps(resource.get("expressions", {}))
        if PREVIEW_STATE_KEY_RE.search(config) or PREVIEW_NAME_RE.search(config):
            problems.append(
                f"{resource.get('address', 'terraform_remote_state')}: "
                "reads preview Terraform state"
            )
    return problems


def find_violations(plan: dict[str, Any]) -> list[str]:
    problems = []
    for change in plan.get("resource_changes", []):
        problems.extend(_resource_change_violations(change))
    problems.extend(_remote_state_violations(plan))
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as handle:
        plan = json.load(handle)
    problems = find_violations(plan)
    if problems:
        print("Platform plan touches preview-workstream resources:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print("OK: plan does not touch preview-workstream resources.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
