"""Bounded distributed lease for control operations and reconcilers.

All callers have a Lambda timeout below the 120-second lease. A paused process
must not outlive its lease; AWS timeout is the enforcing boundary.
"""
import os
import time
from contextlib import contextmanager
from functools import wraps
from uuid import uuid4

from botocore.exceptions import ClientError


@contextmanager
def state_lock():
    if os.getenv("LIVEFOLIO_STATE_LOCKING") != "1":
        yield
        return
    import boto3
    table = boto3.resource("dynamodb").Table(os.getenv("PREVIEW_STATE_TABLE") or os.environ["LIVEFOLIO_PREVIEW_TABLE"])
    token = uuid4().hex
    now = int(time.time())
    try:
        table.put_item(Item={"entityKey": "LOCK#CONTROL", "owner": token, "expiresAt": now + 120},
            ConditionExpression="attribute_not_exists(entityKey) OR expiresAt < :now",
            ExpressionAttributeValues={":now": now})
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise RuntimeError("preview control is busy; retry") from None
        raise
    try:
        yield
    finally:
        table.delete_item(Key={"entityKey": "LOCK#CONTROL"},
            ConditionExpression="#owner = :owner", ExpressionAttributeNames={"#owner": "owner"},
            ExpressionAttributeValues={":owner": token})


def serialized(handler):
    @wraps(handler)
    def invoke(event, context):
        with state_lock():
            return handler(event, context)
    return invoke
