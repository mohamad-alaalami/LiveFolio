"""Private media storage using the API role on AWS or a local directory."""

import os
from shutil import copyfileobj
from typing import BinaryIO
from pathlib import Path

import boto3
from botocore.exceptions import ClientError, BotoCoreError
from fastapi import HTTPException
from fastapi.responses import FileResponse

def store_media(key: str, data: bytes | bytearray | BinaryIO, media_type: str, config: str) -> None:
    # On AWS use a private bucket and the FastAPI task/instance IAM role.
    bucket = os.getenv(f"{config}_BUCKET")
    directory = os.getenv(f"{config}_DIR")
    body = bytes(data) if isinstance(data, bytearray) else data
    try:
        if bucket:
            boto3.client("s3").put_object(
                Bucket=bucket, Key=key, Body=body, ContentType=media_type
            )
            return
        if directory:
            path = Path(directory) / key
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("wb") as output:
                if isinstance(body, bytes):
                    output.write(body)
                else:
                    copyfileobj(body, output)
            return
    except (OSError, ClientError, BotoCoreError):
        raise HTTPException(503) from None
    raise HTTPException(503)


def media_response(key: str, media_type: str, config: str):
    bucket = os.getenv(f"{config}_BUCKET")
    directory = os.getenv(f"{config}_DIR")
    if bucket:
        try:
            url = boto3.client("s3").generate_presigned_url(
                "get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=300,
            )
        except (ClientError, BotoCoreError):
            raise HTTPException(503) from None
        return {"url": url}
    if directory:
        path = Path(directory) / key
        if path.is_file():
            return FileResponse(path, media_type=media_type, headers={"Cache-Control": "no-store"})
        raise HTTPException(404)
    raise HTTPException(503)
