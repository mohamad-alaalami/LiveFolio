"""Unit tests for the token storage helpers; DB-level tests live in test_database.py."""
import json
from unittest.mock import patch
from urllib.error import HTTPError

import pytest
from botocore.exceptions import ClientError

import github_token


class FakeSecrets:
    def __init__(self):
        self.store = {}
        self.deleted = []

    def create_secret(self, Name, SecretString, Tags):
        if Name in self.store:
            raise ClientError({"Error": {"Code": "ResourceExistsException"}}, "CreateSecret")
        self.store[Name] = SecretString

    def put_secret_value(self, SecretId, SecretString):
        if SecretId not in self.store:
            raise ClientError({"Error": {"Code": "ResourceNotFoundException"}}, "PutSecretValue")
        self.store[SecretId] = SecretString

    def delete_secret(self, SecretId, ForceDeleteWithoutRecovery):
        self.store.pop(SecretId, None)
        self.deleted.append(SecretId)


class FakeResponse:
    def __init__(self, status, body):
        self.status, self._body = status, body

    def read(self):
        return self._body.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


def _github_ok(login="joe"):
    return patch("github_token.urlopen", return_value=FakeResponse(200, json.dumps({"login": login})))


def test_feature_is_off_without_a_prefix(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN_SECRET_PREFIX", raising=False)
    with pytest.raises(github_token.HTTPException) as raised:
        github_token._secret_name("abc")
    assert raised.value.status_code == 503


def test_secret_name_uses_the_prefix(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN_SECRET_PREFIX", "/livefolio/test/platform/github-tokens/")
    assert github_token._secret_name("abc-123") == "/livefolio/test/platform/github-tokens/abc-123"


def test_github_login_rejects_an_invalid_token():
    with patch("github_token.urlopen", side_effect=HTTPError("x", 401, "nope", {}, None)):
        with pytest.raises(github_token.HTTPException) as raised:
            github_token._github_login("bad-token-value-xxxxxxxxxxxxxxxxxxxxxxxx")
        assert raised.value.status_code == 422


def test_github_login_returns_the_user():
    with _github_ok("mona"):
        assert github_token._github_login("ghp_" + "x" * 36) == "mona"


def test_github_login_returns_502_when_github_is_down():
    from urllib.error import URLError
    with patch("github_token.urlopen", side_effect=URLError("timeout")):
        with pytest.raises(github_token.HTTPException) as raised:
            github_token._github_login("ghp_" + "x" * 36)
        assert raised.value.status_code == 502
