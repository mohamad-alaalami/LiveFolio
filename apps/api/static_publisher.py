"""Write published portfolios as static files: a private S3 bucket, or a local directory.

Layout (the same under the bucket and under the local directory):

    published/<subdomain>/site.json         the live content, replaced atomically
    published/<subdomain>/media/<file>      images and videos, unique names, immutable

CloudFront serves /published/* from the bucket, so a visitor reads these files and
never calls the backend. Replacing site.json is the single step that makes a new
version public; media is copied first and never overwritten with different content.

Configuration (environment):
    PUBLISHED_BUCKET            private bucket for the static sites (AWS)
    PUBLISHED_DIR               local directory instead of a bucket (development only)
    PUBLISHED_DISTRIBUTION_ID   CloudFront distribution to invalidate after a change
The source media comes from the same settings as media_storage.py.
"""

import json
import os
import shutil
import time
from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from site_content import MEDIA_KEY, SUBDOMAIN, media_name

# Browsers revalidate every time (a cheap 304 from the edge) so unpublish and rollback show at once;
# the CDN may keep it for five minutes between invalidations.
SITE_CACHE = "public, max-age=0, s-maxage=300"
MEDIA_CACHE = "public, max-age=31536000, immutable"
CONTENT_TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp",
                 "mp4": "video/mp4", "webm": "video/webm"}


class PublishError(Exception):
    """A storage or CDN step failed. The message is safe to show to the owner."""


def configured() -> bool:
    return bool(os.getenv("PUBLISHED_BUCKET") or os.getenv("PUBLISHED_DIR"))


def _check(subdomain: str) -> None:
    if not SUBDOMAIN.fullmatch(subdomain):
        raise PublishError("The portfolio address is not valid.")


def _prefix(subdomain: str) -> str:
    _check(subdomain)
    return f"published/{subdomain}/"


def _source(key: str) -> tuple[str, str | None]:
    """Media settings that hold this source key: (bucket, directory)."""
    config = "PROJECT_VIDEO" if key.startswith("project-videos/") else "PORTFOLIO_MEDIA"
    return os.getenv(f"{config}_BUCKET", ""), os.getenv(f"{config}_DIR")


def _wrap(action):
    try:
        return action()
    except (BotoCoreError, ClientError, OSError):
        raise PublishError("The static site could not be written. It will be retried.") from None


def write_site(subdomain: str, content: dict) -> None:
    """Make `content` the live version. Atomic: one object write or one file rename."""
    body = json.dumps(content, separators=(",", ":"), ensure_ascii=False).encode()
    key = _prefix(subdomain) + "site.json"
    bucket, directory = os.getenv("PUBLISHED_BUCKET"), os.getenv("PUBLISHED_DIR")

    def action():
        if bucket:
            boto3.client("s3").put_object(Bucket=bucket, Key=key, Body=body,
                                          ContentType="application/json", CacheControl=SITE_CACHE)
        elif directory:
            path = Path(directory) / key
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_bytes(body)
            os.replace(temporary, path)
        else:
            raise PublishError("Static publishing is not configured.")
    _wrap(action)


def copy_media(subdomain: str, key: str) -> None:
    """Copy one media file from private storage next to the site. Safe to repeat."""
    name = media_name(key)
    target = _prefix(subdomain) + "media/" + name
    content_type = CONTENT_TYPES[name.rsplit(".", 1)[1]]
    source_bucket, source_dir = _source(key)
    bucket, directory = os.getenv("PUBLISHED_BUCKET"), os.getenv("PUBLISHED_DIR")

    def action():
        if bucket:
            if not source_bucket:
                raise PublishError("Media storage is not configured.")
            boto3.client("s3").copy_object(
                Bucket=bucket, Key=target, CopySource={"Bucket": source_bucket, "Key": key},
                MetadataDirective="REPLACE", ContentType=content_type, CacheControl=MEDIA_CACHE)
        elif directory:
            if not source_dir:
                raise PublishError("Media storage is not configured.")
            destination = Path(directory) / target
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(source_dir) / key, destination)
        else:
            raise PublishError("Static publishing is not configured.")
    _wrap(action)


def _list(subdomain: str, sub: str = "") -> list[str]:
    prefix = _prefix(subdomain) + sub
    bucket, directory = os.getenv("PUBLISHED_BUCKET"), os.getenv("PUBLISHED_DIR")
    if bucket:
        keys = []
        paginator = boto3.client("s3").get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            keys.extend(item["Key"] for item in page.get("Contents", []))
        return keys
    if directory:
        root = Path(directory)
        return [path.relative_to(root).as_posix() for path in (root / prefix).rglob("*") if path.is_file()]
    return []


def _delete(keys: list[str]) -> None:
    bucket, directory = os.getenv("PUBLISHED_BUCKET"), os.getenv("PUBLISHED_DIR")
    if bucket:
        client = boto3.client("s3")
        for start in range(0, len(keys), 1000):
            client.delete_objects(Bucket=bucket, Delete={
                "Objects": [{"Key": key} for key in keys[start:start + 1000]], "Quiet": True})
    elif directory:
        for key in keys:
            (Path(directory) / key).unlink(missing_ok=True)


def prune_media(subdomain: str, keep_names: set[str]) -> None:
    """Delete media copies that no live or rollback version references."""
    def action():
        stale = [key for key in _list(subdomain, "media/") if key.rsplit("/", 1)[1] not in keep_names]
        _delete(stale)
    _wrap(action)


def remove_site(subdomain: str) -> None:
    """Take a portfolio offline: delete site.json first (visitors see 'unavailable'), then media."""
    def action():
        site = _prefix(subdomain) + "site.json"
        _delete([site])
        _delete([key for key in _list(subdomain) if key != site])
    _wrap(action)


def invalidate(subdomain: str, everything: bool = False) -> None:
    """Drop the CDN's copy so the change is visible at once. No-op without a distribution."""
    distribution = os.getenv("PUBLISHED_DISTRIBUTION_ID")
    if not distribution:
        return
    _check(subdomain)
    path = f"/published/{subdomain}/" + ("*" if everything else "site.json")

    def action():
        boto3.client("cloudfront").create_invalidation(
            DistributionId=distribution,
            InvalidationBatch={"Paths": {"Quantity": 1, "Items": [path]},
                               "CallerReference": f"{subdomain}-{time.time_ns()}"})
    _wrap(action)


def media_names_for(keys) -> set[str]:
    return {media_name(key) for key in keys if MEDIA_KEY.fullmatch(key)}
