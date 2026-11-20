"""Tests for the backend host files (infrastructure/platform/backend-host/).

Run from the repository root:

    python -m unittest discover -s infrastructure/platform/tests -v

They check what can be checked without AWS: the environment-file renderer, the
shell scripts' syntax (when bash is available), and that the files agree with each
other and with the application.
"""

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOST = Path(__file__).resolve().parents[1] / "backend-host"
REPO_ROOT = Path(__file__).resolve().parents[3]
sys.dont_write_bytecode = True
sys.path.insert(0, str(HOST))

from render_backend_env import render  # noqa: E402

DATABASE = {"host": "db.example.internal", "port": 5432, "dbname": "livefolio"}
SECRET = {"username": "livefolio_admin", "password": "p@ss:/w?rd#1%"}


def parameter(name, value):
    return {"Name": f"/livefolio/dev/platform/backend/env/{name}", "Value": value}


class RenderTests(unittest.TestCase):
    def lines(self, parameters=(), database=DATABASE, secret=SECRET):
        return dict(line.split("=", 1) for line in render(list(parameters), database, secret).splitlines())

    def test_builds_database_url_with_encoded_password_and_tls(self):
        url = self.lines()["DATABASE_URL"]
        self.assertEqual(
            url,
            "postgresql://livefolio_admin:p%40ss%3A%2Fw%3Frd%231%25@db.example.internal:5432/livefolio?sslmode=require",
        )

    def test_url_survives_a_round_trip_through_a_parser(self):
        from urllib.parse import unquote, urlsplit

        parts = urlsplit(self.lines()["DATABASE_URL"])
        self.assertEqual(unquote(parts.password), SECRET["password"])
        self.assertEqual(parts.hostname, "db.example.internal")
        self.assertEqual(parts.path, "/livefolio")

    def test_parameters_become_variables_named_after_the_last_path_segment(self):
        values = self.lines([parameter("COGNITO_ADMIN_GROUP", "admins"), parameter("MONITORING_AWS_REGION", "us-east-1")])
        self.assertEqual(values["COGNITO_ADMIN_GROUP"], "admins")
        self.assertEqual(values["MONITORING_AWS_REGION"], "us-east-1")

    def test_database_url_cannot_come_from_a_parameter(self):
        with self.assertRaises(ValueError):
            render([parameter("DATABASE_URL", "postgresql://x")], DATABASE, SECRET)

    def test_rejects_bad_names_and_line_breaks(self):
        with self.assertRaises(ValueError):
            render([parameter("lowercase", "x")], DATABASE, SECRET)
        with self.assertRaises(ValueError):
            render([parameter("COGNITO_CLIENT_ID", "a\nDATABASE_URL=evil")], DATABASE, SECRET)

    def test_rejects_incomplete_database_or_secret(self):
        with self.assertRaises(ValueError):
            render([], {"host": "h", "port": 5432}, SECRET)
        with self.assertRaises(ValueError):
            render([], DATABASE, {"username": "u"})

    def test_cli_writes_a_private_file(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = {}
            for name, content in (
                ("parameters", [parameter("COGNITO_ADMIN_GROUP", "admins")]),
                ("database", DATABASE),
                ("secret", SECRET),
            ):
                paths[name] = os.path.join(directory, name + ".json")
                with open(paths[name], "w") as handle:
                    json.dump(content, handle)
            output = os.path.join(directory, "backend.env")
            subprocess.run(
                [sys.executable, "-I", str(HOST / "render_backend_env.py"), paths["parameters"],
                 paths["database"], paths["secret"], output],
                check=True,
            )
            self.assertIn("COGNITO_ADMIN_GROUP=admins\n", Path(output).read_text())
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(os.stat(output).st_mode), 0o600)


class HostFileTests(unittest.TestCase):
    def test_scripts_use_unix_line_endings(self):
        for path in (p for p in HOST.iterdir() if p.is_file()):
            self.assertNotIn(b"\r", path.read_bytes(), f"{path.name} has CR characters")

    @unittest.skipUnless(
        shutil.which("bash") and subprocess.run(["bash", "-c", "true"], capture_output=True).returncode == 0,
        "no working bash",
    )
    def test_shell_scripts_parse(self):
        for name in ("run-backend.sh", "check-health.sh"):
            subprocess.run(["bash", "-n", name], cwd=HOST, check=True)

    def test_user_data_fits_the_ec2_limit(self):
        # EC2 accepts at most 16 KB of user data; the files are embedded base64-encoded.
        import base64

        total = sum(len(base64.b64encode(p.read_bytes())) for p in HOST.iterdir() if p.is_file())
        self.assertLess(total, 14_000, "user data is close to the 16 KB EC2 limit")

    def test_service_runs_the_script_that_cloud_init_installs(self):
        unit = (HOST / "livefolio-backend.service").read_text()
        cloud_init = (HOST / "cloud-init.yaml.tftpl").read_text()
        health_unit = (HOST / "livefolio-backend-health.service").read_text()
        self.assertIn("ExecStart=/usr/local/bin/run-backend.sh", unit)
        self.assertIn("path: /usr/local/bin/run-backend.sh", cloud_init)
        self.assertIn("ExecStart=/usr/local/bin/check-backend-health.sh", health_unit)
        self.assertIn("path: /usr/local/bin/check-backend-health.sh", cloud_init)
        self.assertIn("Restart=always", unit)

    def test_every_template_variable_is_supplied_by_terraform(self):
        template = set(re.findall(r"\$\{(\w+)\}", (HOST / "cloud-init.yaml.tftpl").read_text()))
        terraform = (HOST.parent / "backend_host.tf").read_text()
        block = terraform[terraform.index("templatefile("):]
        block = block[: block.index("})")]
        supplied = set(re.findall(r"^\s+(\w+)\s+=", block, re.MULTILINE))
        self.assertEqual(template, supplied)

    def test_run_script_uses_the_variables_cloud_init_defines(self):
        defined = set(re.findall(r"^\s+([A-Z_]+)=\$\{", (HOST / "cloud-init.yaml.tftpl").read_text(), re.MULTILINE))
        script = (HOST / "run-backend.sh").read_text() + (HOST / "check-health.sh").read_text()
        used = set(re.findall(r"\$\{?(REGION|CONFIG_PATH|LOG_GROUP|ECR_REGISTRY|ECR_REPOSITORY|CONTAINER_PORT)\b", script))
        self.assertTrue(used <= defined, used - defined)

    def test_secrets_never_reach_the_command_line_or_a_log(self):
        script = (HOST / "run-backend.sh").read_text()
        self.assertNotIn("DATABASE_URL=", script)
        self.assertIn("--env-file", script)
        self.assertNotRegex(script, r"set -x|bash -x")

    def test_container_is_hardened(self):
        script = (HOST / "run-backend.sh").read_text()
        for flag in ("--read-only", "--cap-drop ALL", "no-new-privileges"):
            self.assertIn(flag, script)

    def test_health_check_matches_the_application_endpoint(self):
        main = (REPO_ROOT / "apps" / "api" / "main.py").read_text()
        self.assertIn('"/health"', main)
        self.assertIn('{"status": "ok"}', main)
        check = (HOST / "check-health.sh").read_text()
        self.assertIn("/health", check)
        self.assertIn('"status":"ok"', check)


if __name__ == "__main__":
    unittest.main()
