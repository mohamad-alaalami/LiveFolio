"""Shared PostgreSQL connection factory with RDS password-rotation recovery."""
import json
import logging
import os
import threading
import time

import boto3
import psycopg
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from psycopg.conninfo import make_conninfo

logger = logging.getLogger("uvicorn.error")

# Bound Secrets Manager traffic during a database/network outage. Concurrent HTTP
# requests and background workers share this cache, but each opens its own
# PostgreSQL connection (no transaction is ever retried).
_REFRESH_COOLDOWN = 10


def _read_secret(arn: str) -> tuple[str, str]:
    client = boto3.client(
        "secretsmanager",
        region_name=arn.split(":")[3],
        config=Config(connect_timeout=2, read_timeout=3, retries={"total_max_attempts": 1}),
    )
    secret = json.loads(client.get_secret_value(SecretId=arn, VersionStage="AWSCURRENT")["SecretString"])
    username, password = secret["username"], secret["password"]
    if not isinstance(username, str) or not username or not isinstance(password, str) or not password:
        raise ValueError("Invalid database secret")
    return username, password


class _CredentialCache:
    def __init__(self):
        self.lock = threading.Lock()
        self.config = None
        self.dsn = None
        self.last_refresh = None

    def _select(self, base_dsn, arn):
        if self.config != (base_dsn, arn):
            self.config = (base_dsn, arn)
            self.dsn = base_dsn
            self.last_refresh = None

    def current(self, base_dsn, arn):
        with self.lock:
            self._select(base_dsn, arn)
            return self.dsn

    def refresh(self, base_dsn, arn, failed_dsn):
        with self.lock:
            self._select(base_dsn, arn)
            # A different request may already have refreshed the credentials.
            if self.dsn != failed_dsn:
                return self.dsn
            now = time.monotonic()
            if self.last_refresh is not None and now - self.last_refresh < _REFRESH_COOLDOWN:
                return None
            try:
                username, password = _read_secret(arn)
                # Preserve the host, database, TLS and any connection options.
                # psycopg escapes credentials, including spaces and punctuation.
                self.dsn = make_conninfo(base_dsn, user=username, password=password)
            except (BotoCoreError, ClientError, ValueError, KeyError, IndexError, TypeError, psycopg.Error):
                # Never log the secret, DSN, or exception text.
                logger.warning("database_credentials_refresh_failed")
                return None
            finally:
                self.last_refresh = time.monotonic()
            return self.dsn


_credentials = _CredentialCache()


def connect_database() -> psycopg.Connection:
    base_dsn = os.getenv("DATABASE_URL")
    if not base_dsn:
        raise psycopg.OperationalError("Database is not configured")
    arn = os.getenv("DATABASE_SECRET_ARN")
    if not arn:
        # Local development, tests and older deployments use DATABASE_URL only.
        return psycopg.connect(base_dsn, connect_timeout=5)

    dsn = _credentials.current(base_dsn, arn)
    try:
        return psycopg.connect(dsn, connect_timeout=5)
    except psycopg.OperationalError:
        # libpq connection failures do not always expose a SQLSTATE. Refresh on
        # a failed connection, but bound AWS calls and never retry any SQL.
        refreshed_dsn = _credentials.refresh(base_dsn, arn, dsn)
        if refreshed_dsn is None:
            raise
        return psycopg.connect(refreshed_dsn, connect_timeout=5)
