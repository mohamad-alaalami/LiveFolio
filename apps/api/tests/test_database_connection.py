from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

import psycopg
import pytest
from botocore.exceptions import ClientError
from psycopg.conninfo import conninfo_to_dict

import database


URL = "postgresql://owner:old@db.internal:5432/livefolio?sslmode=require"
ARN = "arn:aws:secretsmanager:us-east-1:123456789012:secret:rds!db-example"
ROTATED_PASSWORD = "new p@ss:/word?#%\\'"


@pytest.fixture
def managed_database(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("DATABASE_SECRET_ARN", ARN)
    monkeypatch.setattr(database, "_credentials", database._CredentialCache())
    read_secret = Mock(return_value=("owner", ROTATED_PASSWORD))
    monkeypatch.setattr(database, "_read_secret", read_secret)
    return read_secret


def test_local_database_uses_only_configured_url(managed_database, monkeypatch):
    monkeypatch.delenv("DATABASE_SECRET_ARN")
    connect = Mock(return_value=object())
    monkeypatch.setattr(database.psycopg, "connect", connect)
    assert database.connect_database() is connect.return_value
    connect.assert_called_once_with(URL, connect_timeout=5)
    managed_database.assert_not_called()


def test_missing_database_url_fails_without_aws(managed_database, monkeypatch):
    monkeypatch.delenv("DATABASE_URL")
    with pytest.raises(psycopg.OperationalError):
        database.connect_database()
    managed_database.assert_not_called()


def test_healthy_managed_database_does_not_fetch_secret(managed_database, monkeypatch):
    connect = Mock(return_value=object())
    monkeypatch.setattr(database.psycopg, "connect", connect)
    assert database.connect_database() is connect.return_value
    managed_database.assert_not_called()


def test_rotation_refreshes_and_reuses_credentials(managed_database, monkeypatch):
    connection = object()

    def connect(dsn, *, connect_timeout):
        assert connect_timeout == 5
        params = conninfo_to_dict(dsn)
        if params["password"] == "old":
            raise psycopg.OperationalError("password authentication failed")
        assert params == {
            **conninfo_to_dict(URL), "user": "owner", "password": ROTATED_PASSWORD,
        }
        return connection

    mock_connect = Mock(side_effect=connect)
    monkeypatch.setattr(database.psycopg, "connect", mock_connect)
    assert database.connect_database() is connection
    assert database.connect_database() is connection
    managed_database.assert_called_once_with(ARN)
    assert mock_connect.call_count == 3


def test_concurrent_connection_failures_share_one_refresh(managed_database, monkeypatch):
    barrier = Barrier(4, timeout=5)
    connection = object()

    def connect(dsn, **kwargs):
        if conninfo_to_dict(dsn)["password"] == "old":
            barrier.wait()
            raise psycopg.OperationalError("old credential")
        return connection

    monkeypatch.setattr(database.psycopg, "connect", connect)
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(lambda _: database.connect_database(), range(4))) == [connection] * 4
    managed_database.assert_called_once_with(ARN)


def test_database_outage_limits_retries_and_refreshes_again_after_cooldown(managed_database, monkeypatch):
    connect = Mock(side_effect=psycopg.OperationalError("connection refused"))
    monkeypatch.setattr(database.psycopg, "connect", connect)
    now = Mock(return_value=100)
    monkeypatch.setattr(database.time, "monotonic", now)
    for _ in range(2):
        with pytest.raises(psycopg.OperationalError):
            database.connect_database()
    assert connect.call_count == 3  # Two attempts, then only one during cooldown.
    managed_database.assert_called_once_with(ARN)
    now.return_value += database._REFRESH_COOLDOWN + 1
    with pytest.raises(psycopg.OperationalError):
        database.connect_database()
    assert managed_database.call_count == 2


def test_secrets_manager_failure_is_redacted_and_throttled(managed_database, monkeypatch, caplog):
    managed_database.side_effect = ClientError(
        {"Error": {"Code": "AccessDeniedException", "Message": "sensitive payload"}},
        "GetSecretValue",
    )
    connect = Mock(side_effect=psycopg.OperationalError("connection refused"))
    monkeypatch.setattr(database.psycopg, "connect", connect)
    for _ in range(2):
        with pytest.raises(psycopg.OperationalError):
            database.connect_database()
    managed_database.assert_called_once_with(ARN)
    assert connect.call_count == 2
    assert "database_credentials_refresh_failed" in caplog.text
    assert "sensitive payload" not in caplog.text


def test_secret_reader_requests_current_version_in_arn_region(monkeypatch):
    client = Mock()
    client.get_secret_value.return_value = {
        "SecretString": '{"username":"owner","password":"new"}'
    }
    factory = Mock(return_value=client)
    monkeypatch.setattr(database.boto3, "client", factory)
    assert database._read_secret(ARN) == ("owner", "new")
    assert factory.call_args.args == ("secretsmanager",)
    assert factory.call_args.kwargs["region_name"] == "us-east-1"
    client.get_secret_value.assert_called_once_with(SecretId=ARN, VersionStage="AWSCURRENT")
