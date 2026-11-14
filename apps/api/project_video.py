"""Validation and storage settings for project demo videos."""

from typing import BinaryIO

from media_storage import media_response, store_media

MAX_VIDEO_BYTES = 500_000_000
VIDEO_TYPES = {"video/mp4": "mp4", "video/webm": "webm"}


def matches_video_type(data: bytes, media_type: str) -> bool:
    if media_type == "video/mp4":
        return len(data) >= 16 and data[4:8] == b"ftyp"
    return data.startswith(b"\x1a\x45\xdf\xa3")


def store_video(key: str, data: BinaryIO, media_type: str) -> None:
    store_media(key, data, media_type, "PROJECT_VIDEO")


def video_response(key: str):
    media_type = "video/mp4" if key.endswith(".mp4") else "video/webm"
    return media_response(key, media_type, "PROJECT_VIDEO")
