"""Tests for check_env_manifest. Run from the repository root:

    python -m unittest discover -s infrastructure/platform/tests -v
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))

from check_env_manifest import (  # noqa: E402
    env_names_read_by_code,
    run_checks,
    vite_names_read_by_web,
)

REPO_ROOT = Path(__file__).resolve().parents[3]

GOOD_DOCKERFILE = (
    'FROM python:3.12-slim\nEXPOSE 8000\n'
    'CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]\n'
)
GOOD_ENV = "A_NAME=plain\nDB_URL=postgresql://EXAMPLE_USER:EXAMPLE_PASSWORD@EXAMPLE_HOST/db\n"
GOOD_CODE = (
    "import os\n"
    'a = os.getenv("A_NAME")\n'
    'b = os.environ["DB_URL"]\n'
)


def build_repo(directory, code=GOOD_CODE, env=GOOD_ENV, dockerfile=GOOD_DOCKERFILE, vite=""):
    root = Path(directory)
    (root / "apps" / "api" / "tests").mkdir(parents=True)
    (root / "apps" / "web").mkdir(parents=True)
    (root / "apps" / "api" / "main.py").write_text(code, encoding="utf-8")
    (root / "apps" / "api" / "tests" / "test_x.py").write_text(
        'import os\nos.environ.get("TEST_ONLY")\n', encoding="utf-8"
    )
    (root / "apps" / "api" / "Dockerfile").write_text(dockerfile, encoding="utf-8")
    (root / "apps" / "web" / "vite.config.js").write_text(vite, encoding="utf-8")
    if env is not None:
        (root / ".env.example").write_text(env, encoding="utf-8")
    return root


class Detection(unittest.TestCase):
    def test_reads_getenv_get_and_subscript(self):
        with tempfile.TemporaryDirectory() as directory:
            root = build_repo(
                directory,
                code=(
                    "import os\n"
                    'os.getenv("ONE")\nos.environ.get("TWO")\nos.environ["THREE"]\n'
                    'os.getenv(some_variable)\n'
                ),
            )
            self.assertEqual(
                env_names_read_by_code(root / "apps" / "api"), {"ONE", "TWO", "THREE"}
            )

    def test_fstring_media_names_are_resolved_from_call_sites(self):
        code = (
            "import os\n"
            "def store(config):\n"
            '    return os.getenv(f"{config}_BUCKET"), os.getenv(f"{config}_DIR")\n'
            'store_media("k", b"", "image/png", "PORTFOLIO_MEDIA")\n'
            'media_response("k", "video/mp4", "PROJECT_VIDEO")\n'
            'unrelated("lowercase")\n'
        )
        with tempfile.TemporaryDirectory() as directory:
            root = build_repo(directory, code=code)
            self.assertEqual(
                env_names_read_by_code(root / "apps" / "api"),
                {
                    "PORTFOLIO_MEDIA_BUCKET",
                    "PORTFOLIO_MEDIA_DIR",
                    "PROJECT_VIDEO_BUCKET",
                    "PROJECT_VIDEO_DIR",
                },
            )

    def test_names_looked_up_through_a_dictionary_are_found(self):
        code = (
            "import os\n"
            'SOURCES = {"platform": "MONITORING_PLATFORM_LOG_GROUP", "other": "NOT-AN-ENV-NAME"}\n'
            "def group(source):\n"
            "    return os.getenv(SOURCES[source])\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            root = build_repo(directory, code=code)
            self.assertEqual(env_names_read_by_code(root / "apps" / "api"), {"MONITORING_PLATFORM_LOG_GROUP"})

    def test_dictionary_values_are_ignored_when_no_dynamic_lookup_exists(self):
        code = 'import os\nTABLE = {"a": "SOME_CONSTANT_VALUE"}\nos.getenv("REAL_ONE")\n'
        with tempfile.TemporaryDirectory() as directory:
            root = build_repo(directory, code=code)
            self.assertEqual(env_names_read_by_code(root / "apps" / "api"), {"REAL_ONE"})

    def test_vite_variables_are_found_in_web_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = build_repo(directory)
            src = root / "apps" / "web" / "src"
            src.mkdir()
            (src / "a.ts").write_text("x(import.meta.env.VITE_ONE, import.meta.env.VITE_TWO)")
            (src / "a.test.js").write_text("import.meta.env.VITE_IGNORED")
            self.assertEqual(vite_names_read_by_web(root / "apps" / "web"), {"VITE_ONE", "VITE_TWO"})

    def test_test_files_are_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            root = build_repo(directory)
            self.assertNotIn("TEST_ONLY", env_names_read_by_code(root / "apps" / "api"))


class Checks(unittest.TestCase):
    def check(self, **kwargs):
        with tempfile.TemporaryDirectory() as directory:
            return run_checks(build_repo(directory, **kwargs))

    def test_consistent_repo_passes(self):
        self.assertEqual(self.check(), [])

    def test_variable_missing_from_example(self):
        problems = self.check(env="A_NAME=plain\n")
        self.assertTrue(any("DB_URL is read by the code" in p for p in problems))

    def test_unused_variable_in_example(self):
        problems = self.check(env=GOOD_ENV + "UNUSED=1\n")
        self.assertTrue(any("UNUSED is in .env.example" in p for p in problems))

    def test_secret_like_value_must_be_placeholder(self):
        problems = self.check(env="A_NAME=plain\nDB_URL=postgresql://admin:hunter2@db.internal/app\n")
        self.assertTrue(any("DB_URL looks secret-like" in p for p in problems))

    def test_missing_example_file(self):
        self.assertEqual(self.check(env=None), [".env.example is missing"])

    def test_wrong_dockerfile_port(self):
        problems = self.check(dockerfile=GOOD_DOCKERFILE.replace("8000", "9000"))
        self.assertEqual(len(problems), 2)

    def test_vite_outdir_override(self):
        problems = self.check(vite="export default { build: { outDir: 'out' } }")
        self.assertTrue(any("outDir" in p for p in problems))


class RealRepository(unittest.TestCase):
    def test_manifest_matches_the_repository(self):
        self.assertEqual(run_checks(REPO_ROOT), [])


if __name__ == "__main__":
    unittest.main()
