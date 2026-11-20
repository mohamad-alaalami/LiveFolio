"""Build the backend container's environment file from AWS responses.

Run on the backend host by run-backend.sh. It makes no AWS calls itself: the
caller passes three JSON files, so the logic can be unit-tested without AWS.

  parameters   output of `aws ssm get-parameters-by-path --query Parameters`:
               a list of {"Name": ".../env/COGNITO_ISSUER", "Value": "..."}
  database     the JSON in the .../database parameter: host, port, dbname
  secret       the RDS-managed secret's SecretString: username, password

The password is URL-encoded into DATABASE_URL and the result is written with mode
0600. TLS is required (sslmode=require) because the database parameter group sets
rds.force_ssl.
"""
import json
import os
import re
import sys
from urllib.parse import quote

NAME = re.compile(r"[A-Z][A-Z0-9_]*")


def render(parameters, database, secret):
    env = {}
    for item in parameters:
        name = item["Name"].rsplit("/", 1)[-1]
        value = item["Value"]
        if not NAME.fullmatch(name):
            raise ValueError(f"not an environment variable name: {name}")
        if name == "DATABASE_URL":
            raise ValueError("DATABASE_URL is built from the secret, not stored as a parameter")
        if "\n" in value or "\r" in value:
            raise ValueError(f"{name} contains a line break")
        env[name] = value

    for key in ("host", "port", "dbname"):
        if not database.get(key):
            raise ValueError(f"database parameter lacks {key}")
    for key in ("username", "password"):
        if not secret.get(key):
            raise ValueError(f"database secret lacks {key}")

    user = quote(secret["username"], safe="")
    password = quote(secret["password"], safe="")
    env["DATABASE_URL"] = (
        f"postgresql://{user}:{password}@{database['host']}:{database['port']}"
        f"/{database['dbname']}?sslmode=require"
    )
    return "".join(f"{name}={value}\n" for name, value in sorted(env.items()))


def main(argv):
    if len(argv) != 5:
        raise SystemExit("usage: render_backend_env.py PARAMETERS DATABASE SECRET OUTPUT")
    parameters, database, secret = (json.load(open(path)) for path in argv[1:4])
    text = render(parameters, database, secret)
    descriptor = os.open(argv[4], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(text)


if __name__ == "__main__":
    main(sys.argv)
