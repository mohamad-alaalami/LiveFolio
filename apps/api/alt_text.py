"""Writes alt text for a project image with Amazon Nova Lite (Bedrock), for screen readers.

Runs only when IMAGE_ALT_TEXT_REGION names an AWS region (set on AWS). The text is a
suggestion the owner can edit; when Bedrock is off or fails, the upload still succeeds
and the image simply has no alt text yet. Nova Lite costs about $0.0001 per image.
"""

import os
import re
from io import BytesIO

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from PIL import Image, ImageOps

MODEL_ID = "amazon.nova-lite-v1:0"
MAX_LENGTH = 250
PROMPT = (
    "Write alt text for this image from a developer's portfolio project called \"{name}\". "
    "One plain sentence under 125 characters describing what is shown: the screen or scene and "
    "its main content. Do not start with \"Image of\" or \"Picture of\". Reply with the sentence only."
)


def _region() -> str:
    return os.getenv("IMAGE_ALT_TEXT_REGION", "").strip()


def _bedrock():
    return boto3.client("bedrock-runtime", region_name=_region(),
                        config=Config(connect_timeout=3, read_timeout=15, retries={"max_attempts": 2}))


def _small_jpeg(data: bytes) -> bytes:
    with Image.open(BytesIO(data)) as image:
        photo = ImageOps.exif_transpose(image).convert("RGB")
    photo.thumbnail((1024, 1024))
    output = BytesIO()
    photo.save(output, "JPEG", quality=85)
    return output.getvalue()


def clean(text: str) -> str:
    line = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    return re.sub(r"\s+", " ", line).strip(" \"'“”")[:MAX_LENGTH]


def describe_image(data: bytes, project_name: str) -> str | None:
    """A one-sentence description, or None when off or Bedrock did not answer."""
    if not _region():
        return None
    try:
        reply = _bedrock().converse(
            modelId=MODEL_ID,
            messages=[{"role": "user", "content": [
                {"image": {"format": "jpeg", "source": {"bytes": _small_jpeg(data)}}},
                {"text": PROMPT.format(name=(project_name or "Untitled")[:120])},
            ]}],
            inferenceConfig={"maxTokens": 80, "temperature": 0.2},
        )
        text = clean(reply["output"]["message"]["content"][0]["text"])
    except (BotoCoreError, ClientError, KeyError, IndexError, TypeError, OSError):
        return None
    return text or None
