from io import BytesIO

import pytest
from botocore.exceptions import ClientError
from PIL import Image

import alt_text
from alt_text import clean, describe_image


def png():
    output = BytesIO()
    Image.new("RGB", (2000, 1200), "white").save(output, "PNG")
    return output.getvalue()


class FakeBedrock:
    def __init__(self, reply="A task board with three columns of cards.", error=None):
        self.reply, self.error, self.calls = reply, error, []

    def converse(self, **request):
        self.calls.append(request)
        if self.error:
            raise self.error
        return {"output": {"message": {"content": [{"text": self.reply}]}}}


@pytest.fixture
def bedrock(monkeypatch):
    monkeypatch.setenv("IMAGE_ALT_TEXT_REGION", "us-east-1")
    fake = FakeBedrock()
    monkeypatch.setattr(alt_text, "_bedrock", lambda: fake)
    return fake


def test_off_without_a_region(monkeypatch):
    monkeypatch.delenv("IMAGE_ALT_TEXT_REGION", raising=False)
    monkeypatch.setattr(alt_text, "_bedrock", lambda: pytest.fail("Bedrock must not be called"))
    assert describe_image(png(), "Taskline") is None


def test_nova_lite_gets_a_small_jpeg_and_the_project_name(bedrock):
    assert describe_image(png(), "Taskline") == "A task board with three columns of cards."
    request = bedrock.calls[0]
    assert request["modelId"] == "amazon.nova-lite-v1:0"
    image, prompt = request["messages"][0]["content"]
    sent = Image.open(BytesIO(image["image"]["source"]["bytes"]))
    assert sent.format == "JPEG" and max(sent.size) == 1024
    assert '"Taskline"' in prompt["text"]


def test_reply_is_one_clean_line(bedrock):
    bedrock.reply = '  "A dashboard   of API latency."\nExtra commentary the model added.'
    assert describe_image(png(), "Beacon") == "A dashboard of API latency."
    assert len(clean("x" * 900)) == alt_text.MAX_LENGTH


def test_failure_leaves_no_alt_text_instead_of_failing_the_upload(bedrock):
    bedrock.error = ClientError({"Error": {"Code": "ThrottlingException", "Message": "slow"}}, "Converse")
    assert describe_image(png(), "Taskline") is None
    bedrock.error, bedrock.reply = None, "   "
    assert describe_image(png(), "Taskline") is None
