"""Build the static content of a published portfolio from a published snapshot.

The result has the same shape the public API returned (apps/web PortfolioContent),
except that image and video addresses point at the static copies under
/published/<subdomain>/media/, so a visitor never needs the backend for presentation.
"""

import re

from personal_draft import PersonalDraft
from record_sections import RecordSections

PUBLISHED_URL_PREFIX = "/published"
PROJECT_FIELDS = ("name", "description", "screenshotUrl", "imageAlt", "siteUrl", "demoUsername", "demoPassword")
MEDIA_KEY = re.compile(
    r"(portfolio-images|project-videos)/[0-9a-f-]{36}/(portrait|projects/[0-9a-f-]{36})/[0-9a-f-]{36}\.(jpg|png|webp|mp4|webm)"
    r"|project-videos/[0-9a-f-]{36}/[0-9a-f-]{36}/[0-9a-f-]{36}\.(mp4|webm)"
)
SUBDOMAIN = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")


def media_name(key: str) -> str:
    """Name of a media file in the static copy. Keys already end in a unique UUID."""
    if not MEDIA_KEY.fullmatch(key):
        raise ValueError("unexpected media key")
    return key.rsplit("/", 1)[1]


def media_url(subdomain: str, key: str) -> str:
    return f"{PUBLISHED_URL_PREFIX}/{subdomain}/media/{media_name(key)}"


def build_site(snapshot: dict, subdomain: str, launchable: set[str]):
    """Return (content, media_keys) for one snapshot.

    `launchable` holds the IDs of live projects whose current image matches the
    snapshot; only those get a Launch button.
    """
    if not SUBDOMAIN.fullmatch(subdomain):
        raise ValueError("invalid subdomain")
    content = {key: snapshot[key] for key in (
        *PersonalDraft.model_fields, *RecordSections.model_fields
    ) if key in snapshot}
    media = []
    if snapshot.get("portraitKey"):
        content["portraitUrl"] = media_url(subdomain, snapshot["portraitKey"])
        media.append(snapshot["portraitKey"])
    content["projects"] = []
    for project in snapshot.get("projects", []):
        item = {key: project[key] for key in ("id", "kind", "repositoryUrl", *PROJECT_FIELDS) if key in project}
        if project["id"] in launchable:
            item["canLaunch"] = True
        if project.get("imageKey"):
            item["screenshotUrl"] = media_url(subdomain, project["imageKey"])
            media.append(project["imageKey"])
        if project.get("videoKey"):
            item["videoUrl"] = media_url(subdomain, project["videoKey"])
            media.append(project["videoKey"])
        content["projects"].append(item)
    return content, media


def snapshot_media_keys(snapshot: dict | None) -> set[str]:
    if not snapshot:
        return set()
    keys = {snapshot["portraitKey"]} if snapshot.get("portraitKey") else set()
    for project in snapshot.get("projects", []):
        keys.update(project[name] for name in ("imageKey", "videoKey") if project.get(name))
    return keys
