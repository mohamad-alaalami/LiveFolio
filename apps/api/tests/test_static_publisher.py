"""The S3 and CloudFront side of publishing, with a recording fake in place of boto3."""

import json
from uuid import uuid4

import pytest

import static_publisher
from site_content import build_site, media_name, snapshot_media_keys

PORTFOLIO = str(uuid4())
PROJECT = str(uuid4())
PORTRAIT = f"portfolio-images/{PORTFOLIO}/portrait/{uuid4()}.png"
IMAGE = f"portfolio-images/{PORTFOLIO}/projects/{PROJECT}/{uuid4()}.webp"
VIDEO = f"project-videos/{PORTFOLIO}/{PROJECT}/{uuid4()}.mp4"


class FakeClient:
    def __init__(self, store):
        self.store = store

    def put_object(self, **kwargs):
        self.store["puts"].append(kwargs)

    def copy_object(self, **kwargs):
        self.store["copies"].append(kwargs)

    def delete_objects(self, **kwargs):
        self.store["deletes"].extend(item["Key"] for item in kwargs["Delete"]["Objects"])

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        store = self.store

        class Paginator:
            def paginate(self, Bucket, Prefix):
                yield {"Contents": [{"Key": key} for key in store["existing"] if key.startswith(Prefix)]}

        return Paginator()

    def create_invalidation(self, **kwargs):
        self.store["invalidations"].append(kwargs)


@pytest.fixture
def aws(monkeypatch):
    store = {"puts": [], "copies": [], "deletes": [], "invalidations": [], "existing": []}
    monkeypatch.setattr(static_publisher.boto3, "client", lambda service, **kw: FakeClient(store))
    monkeypatch.setenv("PUBLISHED_BUCKET", "published-bucket")
    monkeypatch.setenv("PUBLISHED_DISTRIBUTION_ID", "E123")
    monkeypatch.setenv("PORTFOLIO_MEDIA_BUCKET", "media-bucket")
    monkeypatch.setenv("PROJECT_VIDEO_BUCKET", "media-bucket")
    monkeypatch.delenv("PUBLISHED_DIR", raising=False)
    return store


def test_site_json_is_one_object_with_short_cache(aws):
    static_publisher.write_site("ada", {"name": "Ada"})
    (put,) = aws["puts"]
    assert put["Bucket"] == "published-bucket" and put["Key"] == "published/ada/site.json"
    assert put["ContentType"] == "application/json" and put["CacheControl"] == "public, max-age=0, s-maxage=300"
    assert json.loads(put["Body"]) == {"name": "Ada"}
    assert "ACL" not in put  # access comes from the bucket policy, never from object ACLs


def test_media_is_copied_inside_s3_with_immutable_cache(aws):
    static_publisher.copy_media("ada", VIDEO)
    (copy,) = aws["copies"]
    assert copy["CopySource"] == {"Bucket": "media-bucket", "Key": VIDEO}
    assert copy["Key"] == "published/ada/media/" + VIDEO.rsplit("/", 1)[1]
    assert copy["ContentType"] == "video/mp4" and "immutable" in copy["CacheControl"]


def test_prune_keeps_referenced_media_and_remove_deletes_everything(aws):
    keep, drop = media_name(PORTRAIT), media_name(IMAGE)
    aws["existing"] = ["published/ada/site.json", f"published/ada/media/{keep}", f"published/ada/media/{drop}",
                       "published/other/media/" + drop]
    static_publisher.prune_media("ada", {keep})
    assert aws["deletes"] == [f"published/ada/media/{drop}"]  # another portfolio's files are never touched
    aws["deletes"].clear()
    static_publisher.remove_site("ada")
    assert aws["deletes"][0] == "published/ada/site.json"  # offline first, then the media
    assert set(aws["deletes"]) == {"published/ada/site.json", f"published/ada/media/{keep}", f"published/ada/media/{drop}"}


def test_invalidation_names_one_portfolio(aws):
    static_publisher.invalidate("ada")
    static_publisher.invalidate("ada", everything=True)
    paths = [call["InvalidationBatch"]["Paths"]["Items"] for call in aws["invalidations"]]
    assert paths == [["/published/ada/site.json"], ["/published/ada/*"]]
    assert all(call["DistributionId"] == "E123" for call in aws["invalidations"])


def test_invalidation_is_skipped_without_a_distribution(aws, monkeypatch):
    monkeypatch.delenv("PUBLISHED_DISTRIBUTION_ID")
    static_publisher.invalidate("ada")
    assert not aws["invalidations"]


@pytest.mark.parametrize("name", ["", "UPPER", "a/b", "../x", "a.b", "-a", "a" * 64])
def test_bad_names_never_reach_storage(aws, name):
    with pytest.raises(static_publisher.PublishError):
        static_publisher.write_site(name, {})
    with pytest.raises(static_publisher.PublishError):
        static_publisher.remove_site(name)
    assert not aws["puts"] and not aws["deletes"]


def test_unexpected_media_keys_are_refused():
    for key in ("portfolio-images/x/../../etc/passwd", "other/" + PORTRAIT, PORTRAIT + ".exe", "site.json"):
        with pytest.raises(ValueError):
            media_name(key)


def test_site_content_points_at_static_media_and_hides_storage_keys():
    snapshot = {"name": "Ada", "portraitKey": PORTRAIT, "projects": [
        {"id": PROJECT, "kind": "live", "name": "App", "repositoryUrl": "https://github.com/a/b",
         "imageKey": IMAGE, "videoKey": VIDEO},
        {"id": str(uuid4()), "kind": "regular", "name": "Notes"},
    ]}
    content, media = build_site(snapshot, "ada", {PROJECT})
    assert content["portraitUrl"] == "/published/ada/media/" + media_name(PORTRAIT)
    assert content["projects"][0]["videoUrl"] == "/published/ada/media/" + media_name(VIDEO)
    assert [project["kind"] for project in content["projects"]] == ["live", "regular"]
    assert content["projects"][0]["canLaunch"] is True and "canLaunch" not in content["projects"][1]
    assert set(media) == {PORTRAIT, IMAGE, VIDEO} == snapshot_media_keys(snapshot)
    serialized = json.dumps(content)
    assert "portraitKey" not in serialized and "imageKey" not in serialized and "videoKey" not in serialized
    assert "portfolio-images/" not in serialized and "project-videos/" not in serialized
