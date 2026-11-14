"""Store project videos privately. Keep only an object key in PostgreSQL."""

import os
from pathlib import Path

import boto3
from botocore.exceptions import ClientError, BotoCoreError
from fastapi import HTTPException
from fastapi.responses import FileResponse

MAX_VIDEO_BYTES = 25 * 1024 * 1024
VIDEO_TYPES = {"video/mp4": "mp4", "video/webm": "webm"}


def matches_video_type(data: bytearray, media_type: str) -> bool:
    if media_type == "video/mp4":
        return len(data) >= 16 and data[4:8] == b"ftyp"
    return data.startswith(b"\x1a\x45\xdf\xa3")


def store_video(key: str, data: bytearray, media_type: str) -> None:
    # On AWS use a private bucket and the FastAPI task/instance IAM role.
    bucket = os.getenv("PROJECT_VIDEO_BUCKET")
    directory = os.getenv("PROJECT_VIDEO_DIR")
    try:
        if bucket:
            boto3.client("s3").put_object(
                Bucket=bucket, Key=key, Body=bytes(data), ContentType=media_type
            )
            return
        if directory:
            path = Path(directory) / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            return
    except (OSError, ClientError, BotoCoreError):
        raise HTTPException(503) from None
    raise HTTPException(503)


def video_response(key: str):
    bucket = os.getenv("PROJECT_VIDEO_BUCKET")
    directory = os.getenv("PROJECT_VIDEO_DIR")
    media_type = "video/mp4" if key.endswith(".mp4") else "video/webm"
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
