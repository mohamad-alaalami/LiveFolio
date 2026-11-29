from io import BytesIO

import pytest
from botocore.exceptions import ClientError
from PIL import Image

import portrait_check
from portrait_check import PortraitRejected, check_portrait


def image(fmt="PNG", size=(40, 30)):
    output = BytesIO()
    Image.new("RGB", size, "white").save(output, fmt)
    return output.getvalue()


def face(width, height, confidence=99.5):
    return {"BoundingBox": {"Width": width, "Height": height, "Left": .1, "Top": .1}, "Confidence": confidence}


class FakeRekognition:
    def __init__(self, faces=(), labels=(), error=None):
        self.faces, self.labels, self.error, self.images = list(faces), list(labels), error, []

    def detect_moderation_labels(self, Image, MinConfidence):
        if self.error:
            raise self.error
        self.images.append(Image["Bytes"])
        return {"ModerationLabels": self.labels}

    def detect_faces(self, Image):
        return {"FaceDetails": self.faces}


@pytest.fixture
def rekognition(monkeypatch):
    monkeypatch.setenv("PORTRAIT_CHECK_REGION", "us-east-1")
    fake = FakeRekognition()
    monkeypatch.setattr(portrait_check, "_rekognition", lambda: fake)
    return fake


def rejection(data=None):
    with pytest.raises(PortraitRejected) as raised:
        check_portrait(data or image())
    return raised.value.status, raised.value.code


def test_off_without_a_region(monkeypatch):
    monkeypatch.delenv("PORTRAIT_CHECK_REGION", raising=False)
    monkeypatch.setattr(portrait_check, "_rekognition", lambda: pytest.fail("Rekognition must not be called"))
    check_portrait(image())


def test_one_clear_face_is_accepted(rekognition):
    rekognition.faces = [face(.3, .4)]
    check_portrait(image())


def test_rekognition_gets_a_jpeg_even_for_webp(rekognition):
    rekognition.faces = [face(.3, .4)]
    check_portrait(image("WEBP", (3000, 2000)))
    sent = Image.open(BytesIO(rekognition.images[0]))
    assert sent.format == "JPEG" and max(sent.size) == portrait_check.MAX_SIDE


def test_no_face_is_rejected(rekognition):
    assert rejection() == (422, "portrait_no_face")
    rekognition.faces = [face(.3, .4, confidence=60)]  # a blurry maybe-face does not count
    assert rejection() == (422, "portrait_no_face")


def test_group_photo_is_rejected_but_a_face_in_the_background_is_not(rekognition):
    rekognition.faces = [face(.3, .4), face(.25, .3)]
    assert rejection() == (422, "portrait_several_faces")
    rekognition.faces = [face(.3, .4), face(.04, .05)]  # someone far behind
    check_portrait(image())


def test_a_tiny_face_is_rejected(rekognition):
    rekognition.faces = [face(.1, .1)]
    assert rejection() == (422, "portrait_face_too_small")


@pytest.mark.parametrize("label", [
    {"Name": "Explicit Nudity", "ParentName": ""},
    {"Name": "Graphic Violence", "ParentName": "Violence"},
    {"Name": "Middle Finger", "ParentName": "Rude Gestures"},
])
def test_unsuitable_content_is_rejected_even_with_a_face(rekognition, label):
    rekognition.faces = [face(.3, .4)]
    rekognition.labels = [label | {"Confidence": 95}]
    assert rejection() == (422, "portrait_unsuitable")


def test_swimwear_or_a_drink_is_allowed(rekognition):
    rekognition.faces = [face(.3, .4)]
    rekognition.labels = [{"Name": "Swimwear or Underwear", "ParentName": "", "Confidence": 90},
                          {"Name": "Alcohol", "ParentName": "", "Confidence": 90}]
    check_portrait(image())


def test_service_failure_is_temporary(rekognition):
    rekognition.error = ClientError({"Error": {"Code": "ThrottlingException", "Message": "slow down"}}, "DetectModerationLabels")
    assert rejection() == (503, "portrait_check_unavailable")
