"""Private draft jobs. Only the platform's owner API may create or accept jobs."""
import json
import os
import re
from uuid import NAMESPACE_URL, uuid5

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .demo_video_contract import LANGUAGES, VOICES, Plan, reject_credentials
from .models import Identifier, VisitorHeartbeat

router = APIRouter(prefix="/v1/demo-videos")


def client(service):
    return boto3.client(service, region_name="us-east-1", config=Config(signature_version="s3v4") if service == "s3" else Config())


def bucket():
    value = os.getenv("DEMO_VIDEO_BUCKET")
    if not value:
        raise HTTPException(503, "AI demo videos are not available yet.")
    return value


def key(job, name):
    if not re.fullmatch(r"(plan|film)-[0-9a-f]{32}", job):
        raise HTTPException(404, "Video job not found.")
    return f"jobs/{job}/{name}"


def put(job, name, value):
    client("s3").put_object(Bucket=bucket(), Key=key(job, name), Body=json.dumps(value).encode(), ContentType="application/json")


def get(job, name, default=None):
    try:
        return json.loads(client("s3").get_object(Bucket=bucket(), Key=key(job, name))["Body"].read())
    except ClientError as error:
        if error.response["Error"]["Code"] in {"NoSuchKey", "404"}:
            return default
        raise


def signed(job, name, method="get_object"):
    return client("s3").generate_presigned_url(method, Params={"Bucket": bucket(), "Key": key(job, name)}, ExpiresIn=900)


def execution(job):
    kind = job.split("-")[0]
    key(job, "")
    arn = os.environ[f"DEMO_VIDEO_{kind.upper()}_ARN"]
    return arn.replace(":stateMachine:", ":execution:") + ":" + job


class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requestId: Identifier
    portfolioId: Identifier
    projectId: Identifier
    deploymentJobId: Identifier
    language: str = "en-US"
    readme: str = Field(default="", max_length=6000)
    description: str = Field(default="", max_length=2000)
    projectName: str = Field(default="", max_length=120)
    plan: Plan | None = None
    intro: dict = Field(default_factory=dict)
    outro: dict = Field(default_factory=dict)
    login: dict[str, str] = Field(default_factory=dict, max_length=2)


def start(kind, body):
    if body.language not in VOICES or (kind == "film" and (body.plan is None or body.plan.language != body.language)):
        raise HTTPException(422, "Choose a supported language and plan.")
    if set(body.login) - {"username", "password"} or any(len(v) > 120 for v in body.login.values()):
        raise HTTPException(422, "Invalid demo login.")
    safe = body.model_dump(exclude={"login"})
    reject_credentials(safe, body.login)
    job = kind + "-" + uuid5(NAMESPACE_URL, f"{body.portfolioId}/{body.projectId}/{kind}/{body.requestId}").hex
    # Credentials stay in encrypted execution/task input, never in draft files or logs.
    payload = json.dumps({"jobId": job, "login": body.login}, sort_keys=True)
    previous = get(job, "input.json")
    if previous and previous != safe:
        raise HTTPException(409, "Use a new request for a changed plan.")
    if previous is None:
        put(job, "input.json", safe)
    try:
        client("stepfunctions").start_execution(stateMachineArn=os.environ[f"DEMO_VIDEO_{kind.upper()}_ARN"], name=job, input=payload)
    except ClientError as error:
        if error.response["Error"]["Code"] != "ExecutionAlreadyExists":
            raise
    return {"jobId": job}


@router.get("/configuration")
def configuration():
    bucket()
    return {"languages": [{"code": code, "name": LANGUAGES[code]} for code in VOICES]}


@router.post("/plans")
def plan(body: JobRequest):
    return start("plan", body)


@router.post("/films")
def film(body: JobRequest):
    return start("film", body)


@router.get("/{job_id}")
def status(job_id: str):
    source = get(job_id, "input.json")
    if not source or get(job_id, "deleted.json"):
        raise HTTPException(404, "Video job not found.")
    state = client("stepfunctions").describe_execution(executionArn=execution(job_id))["status"]
    result = get(job_id, "result.json")
    ready = state == "SUCCEEDED" and result and result.get("state") == "READY"
    reply = {"kind": job_id.split("-")[0], "state": "READY" if ready else "RUNNING" if state == "RUNNING" else "FAILED",
             "progress": get(job_id, "progress.json", {"label": "Starting the demo", "step": 0, "total": 1})}
    if ready and reply["kind"] == "plan":
        reply["plan"] = get(job_id, "plan.json")
    elif result:
        reply["result"] = {k: result[k] for k in ("durationSeconds", "skipped") if k in result}
        if ready:
            reply["result"]["videoUrl"] = signed(job_id, "video.mp4")
    if reply["state"] == "FAILED":
        reply["error"] = (result or {}).get("error", "Lumi could not finish this video. Please try again.")
    return reply


@router.get("/{job_id}/heartbeat")
def heartbeat(job_id: str):
    from .api import service
    if get(job_id, "deleted.json"):
        raise HTTPException(410, "Video job cancelled.")
    session = get(job_id, "session.json")
    if not session:
        raise HTTPException(404, "Video session not found.")
    service.heartbeat(VisitorHeartbeat(**session))
    return {"ok": True}


@router.delete("/{job_id}", status_code=204)
def discard(job_id: str):
    # Tombstone first: an in-flight task loses its heartbeat and cannot be accepted.
    put(job_id, "deleted.json", {"deleted": True})
    sf = client("stepfunctions")
    if sf.describe_execution(executionArn=execution(job_id))["status"] == "RUNNING":
        sf.stop_execution(executionArn=execution(job_id), cause="Owner discarded the draft")
    s3 = client("s3")
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket(), Prefix=key(job_id, "")):
        objects = [{"Key": item["Key"]} for item in page.get("Contents", []) if not item["Key"].endswith("/deleted.json")]
        if objects:
            s3.delete_objects(Bucket=bucket(), Delete={"Objects": objects})
