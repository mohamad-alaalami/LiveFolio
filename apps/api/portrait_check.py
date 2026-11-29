"""Checks that an uploaded portrait shows one person and nothing unsuitable for a portfolio.

Runs only when PORTRAIT_CHECK_REGION names an AWS region (set on AWS). Locally and in
tests it is unset, so every valid image is accepted as before.

Amazon Rekognition gets a downscaled JPEG copy (it does not read WebP and caps images at
5 MB) through two calls, DetectModerationLabels and DetectFaces, at about $0.001 each.
Rekognition does not keep the image. The rules are deliberately simple:
  * no moderation label from BLOCKED (nudity, violence, gore, hate symbols, rude gestures),
  * at least one clear face,
  * no second face of similar size (a group photo), and
  * the face is not a speck in a landscape.
"""

import os
from io import BytesIO

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from PIL import Image, ImageOps

# Top-level and second-level names in Rekognition's moderation taxonomy (v7, with the
# older v6 names it may still return). Swimwear, alcohol and tobacco are not blocked.
BLOCKED = {
    "Explicit", "Explicit Nudity", "Nudity", "Exposed Female Genitalia", "Exposed Male Genitalia",
    "Non-Explicit Nudity of Intimate parts and Kissing", "Non-Explicit Nudity",
    "Violence", "Graphic Violence", "Visually Disturbing", "Hate Symbols", "Rude Gestures",
}
MODERATION_CONFIDENCE = 80
FACE_CONFIDENCE = 90
MIN_FACE_AREA = 0.02      # the face covers at least 2% of the photo
SECOND_FACE_SHARE = 0.25  # another face at least a quarter the size of the main one: two people
MAX_SIDE = 1280


class PortraitRejected(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(code)
        self.status, self.code, self.message = status, code, message


def _region() -> str:
    return os.getenv("PORTRAIT_CHECK_REGION", "").strip()


def _rekognition():
    return boto3.client("rekognition", region_name=_region(),
                        config=Config(connect_timeout=3, read_timeout=8, retries={"max_attempts": 2}))


def _small_jpeg(data: bytes) -> bytes:
    with Image.open(BytesIO(data)) as image:
        photo = ImageOps.exif_transpose(image).convert("RGB")
    photo.thumbnail((MAX_SIDE, MAX_SIDE))
    output = BytesIO()
    photo.save(output, "JPEG", quality=85)
    return output.getvalue()


def check_portrait(data: bytes) -> None:
    """Raise PortraitRejected when the photo is not a usable portrait; return otherwise."""
    if not _region():
        return
    image = {"Bytes": _small_jpeg(data)}
    try:
        client = _rekognition()
        labels = client.detect_moderation_labels(Image=image, MinConfidence=MODERATION_CONFIDENCE)["ModerationLabels"]
        faces = client.detect_faces(Image=image)["FaceDetails"]
    except (BotoCoreError, ClientError):
        raise PortraitRejected(503, "portrait_check_unavailable",
                               "We couldn’t check the photo right now. Try again in a minute.") from None

    if any(label.get("Name") in BLOCKED or label.get("ParentName") in BLOCKED for label in labels):
        raise PortraitRejected(422, "portrait_unsuitable",
                               "This photo can’t be used on a portfolio. Choose a different one.")
    areas = sorted((face["BoundingBox"]["Width"] * face["BoundingBox"]["Height"]
                    for face in faces if face.get("Confidence", 0) >= FACE_CONFIDENCE), reverse=True)
    if not areas:
        raise PortraitRejected(422, "portrait_no_face",
                               "We couldn’t find a face in this photo. Use a clear photo of yourself.")
    if len(areas) > 1 and areas[1] >= areas[0] * SECOND_FACE_SHARE:
        raise PortraitRejected(422, "portrait_several_faces",
                               "This photo shows more than one person. Use a photo of just you.")
    if areas[0] < MIN_FACE_AREA:
        raise PortraitRejected(422, "portrait_face_too_small",
                               "Your face is too small in this photo. Use a closer photo, or crop it.")
