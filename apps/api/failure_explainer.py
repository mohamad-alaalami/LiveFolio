"""Lumi explains why a live project failed, in plain words, with one concrete fix.

Two moments:
  * a build fails during Publish: the end of the CodeBuild log (MONITORING_PREVIEW_BUILD_LOG_GROUP,
    stream build/<build id>) replaces the generic "Container build ended with status FAILED";
  * the owner asks why a demo didn't start: the project's recent container output (the same
    window the diagnostics report reads).
Log lines are redacted (preview_diagnostics.redact) before Amazon Nova Lite sees them, and the
owner only ever sees Lumi's explanation, never the raw log. Any failure here falls back to the
old reason, so a broken explainer can never break Publish.
"""
import json
import os
import re

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from monitoring import monitoring_client
from preview_diagnostics import redact

MODEL_ID = "amazon.nova-lite-v1:0"
TAIL_LINES = 120
MAX_PAGES = 10

PROMPT = """You are Lumi, helping a developer whose project failed to {moment} as a LiveFolio live demo.
LiveFolio builds ONE Dockerfile on x86-64 Linux (15 minute limit) and runs one container with 0.25 vCPU and
512 MB memory, listening on 0.0.0.0 at the project's container port ({port}); the health check path ({health})
must answer HTTP 200. No database is provided; files reset on every start.
Project settings: Dockerfile "{dockerfile}", branch/commit "{revision}".

Read the log below and reply with ONLY one JSON object:
{{"why": one or two plain sentences saying what went wrong, "fix": one concrete action the developer should take}}
The fix must be the smallest exact change: name the file and line to edit, the command to run, or the LiveFolio setting to change.
Quote the exact file, command, package or port from the log when it helps. If the log does not show the cause,
say what to check first instead of guessing.

LOG (last lines, secrets removed):
{log}"""


def _region():
    return os.getenv("IMAGE_ALT_TEXT_REGION", "").strip()


def _bedrock():
    return boto3.client("bedrock-runtime", region_name=_region(),
                        config=Config(connect_timeout=3, read_timeout=20, retries={"max_attempts": 2}))


def build_log_tail(build_id: str | None) -> list[str]:
    """The last lines of one CodeBuild run, redacted; [] when not configured or unreadable."""
    group = os.getenv("MONITORING_PREVIEW_BUILD_LOG_GROUP", "").strip()
    if not group or not build_id or not os.getenv("MONITORING_AWS_REGION"):
        return []
    stream = "build/" + build_id.split(":")[-1]
    params = {"logGroupName": group, "logStreamNames": [stream], "unmask": False}
    lines: list[str] = []
    try:
        with monitoring_client("logs") as logs:
            for _ in range(MAX_PAGES):
                page = logs.filter_log_events(**params)
                lines.extend(text for text in (redact(event["message"]) for event in page["events"]) if text)
                lines = lines[-TAIL_LINES:]
                if not page.get("nextToken"):
                    break
                params["nextToken"] = page["nextToken"]
    except (BotoCoreError, ClientError, KeyError):
        return []
    return lines


def parse(text: str) -> str | None:
    start, end = text.find("{"), text.rfind("}")
    if not 0 <= start < end:
        return None
    try:
        value = json.loads(text[start:end + 1])
    except ValueError:
        return None
    why = re.sub(r"\s+", " ", str(value.get("why") or "")).strip()
    fix = re.sub(r"\s+", " ", str(value.get("fix") or "")).strip()
    if not why or not fix:
        return None
    return f"{why[:400]} To fix it: {fix[:400]}"


def explain(moment: str, lines: list[str], settings: dict) -> str | None:
    """Lumi's "why + fix" sentence, or None when off, without logs, or unavailable."""
    if not _region() or not lines:
        return None
    prompt = PROMPT.format(moment=moment, port=settings.get("containerPort", "?"),
                           health=settings.get("healthCheckPath", "/"), dockerfile=settings.get("dockerfilePath", "Dockerfile"),
                           revision=settings.get("revision", "?"), log="\n".join(lines[-TAIL_LINES:]))
    try:
        reply = _bedrock().converse(modelId=MODEL_ID, messages=[{"role": "user", "content": [{"text": prompt}]}],
                                    inferenceConfig={"maxTokens": 300, "temperature": 0.1})
        return parse(reply["output"]["message"]["content"][0]["text"])
    except (BotoCoreError, ClientError, KeyError, IndexError, TypeError):
        return None


def explain_build(build_id: str | None, settings: dict) -> str | None:
    return explain("build", build_log_tail(build_id), settings)
