"""Check that .env.example matches the environment variables the code reads.

Usage:
    python infrastructure/platform/tests/check_env_manifest.py [repository-root]

Fails when:
  * the API code (apps/api, excluding tests) or the web code (VITE_* in apps/web/src)
    reads a variable missing from .env.example,
  * .env.example lists a variable that no code reads,
  * a secret-like value in .env.example is not an obvious placeholder,
  * the Dockerfile EXPOSE port or uvicorn --port differs from EXPECTED_PORT,
  * apps/web/vite.config.js overrides the build output directory.

Only the Python standard library is used.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

EXPECTED_PORT = "8000"
SECRET_SUFFIXES = ("URL", "KEY", "SECRET", "PASSWORD", "TOKEN")
ENV_LINE_RE = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")


MEDIA_FUNCTIONS = {"store_media", "media_response"}
CONFIG_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$")
VITE_ENV_RE = re.compile(r"import\.meta\.env\.(VITE_[A-Z0-9_]+)")


def env_names_read_by_code(api_dir: Path) -> set[str]:
    """Environment variables read by the API (Python) code.

    Besides plain os.getenv("X") reads, this resolves the f-string pattern
    os.getenv(f"{config}_BUCKET") by collecting the string-literal config names
    passed to the media helpers (for example "PORTFOLIO_MEDIA").
    """
    names: set[str] = set()
    suffixes: set[str] = set()
    configs: set[str] = set()
    for path in sorted(api_dir.rglob("*.py")):
        relative = path.relative_to(api_dir)
        if relative.parts and relative.parts[0] == "tests":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        dynamic_lookup = False
        for node in ast.walk(tree):
            name = _env_name(node)
            if name is not None:
                names.add(name)
            suffix = _env_name_suffix(node)
            if suffix is not None:
                suffixes.add(suffix)
            configs.update(_media_configs(node))
            argument = _env_call_argument(node)
            if argument is not None and not isinstance(argument, (ast.Constant, ast.JoinedStr)):
                dynamic_lookup = True
        if dynamic_lookup:
            # os.getenv(table[key]): the names are the string values of dictionaries in this module.
            for node in ast.walk(tree):
                if isinstance(node, ast.Dict):
                    for value in node.values:
                        if (
                            isinstance(value, ast.Constant)
                            and isinstance(value.value, str)
                            and ENV_NAME_RE.match(value.value)
                        ):
                            names.add(value.value)
    names.update(config + suffix for config in configs for suffix in suffixes)
    return names


def vite_names_read_by_web(web_dir: Path) -> set[str]:
    names: set[str] = set()
    src = web_dir / "src"
    if not src.is_dir():
        return names
    for path in sorted(src.rglob("*")):
        if path.suffix in {".js", ".jsx", ".ts", ".tsx"} and ".test." not in path.name:
            names.update(VITE_ENV_RE.findall(path.read_text(encoding="utf-8")))
    return names


def _env_call_argument(node: ast.AST) -> ast.AST | None:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args:
        func = node.func
        if func.attr == "getenv" and isinstance(func.value, ast.Name) and func.value.id == "os":
            return node.args[0]
        if func.attr == "get" and _is_os_environ(func.value):
            return node.args[0]
    return None


def _env_name_suffix(node: ast.AST) -> str | None:
    # os.getenv(f"{config}_BUCKET") -> "_BUCKET"
    argument = _env_call_argument(node)
    if (
        isinstance(argument, ast.JoinedStr)
        and len(argument.values) == 2
        and isinstance(argument.values[0], ast.FormattedValue)
        and isinstance(argument.values[1], ast.Constant)
        and isinstance(argument.values[1].value, str)
    ):
        return argument.values[1].value
    return None


def _media_configs(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Call):
        func = node.func
        called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
        if called in MEDIA_FUNCTIONS:
            return [
                arg.value
                for arg in node.args
                if isinstance(arg, ast.Constant)
                and isinstance(arg.value, str)
                and CONFIG_NAME_RE.match(arg.value)
            ]
    return []


def _is_os_environ(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "environ"
        and isinstance(node.value, ast.Name)
        and node.value.id == "os"
    )


def _first_string_arg(call: ast.Call) -> str | None:
    if call.args and isinstance(call.args[0], ast.Constant):
        value = call.args[0].value
        if isinstance(value, str):
            return value
    return None


def _env_name(node: ast.AST) -> str | None:
    # os.getenv("X") and os.environ.get("X")
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        func = node.func
        if (
            func.attr == "getenv"
            and isinstance(func.value, ast.Name)
            and func.value.id == "os"
        ):
            return _first_string_arg(node)
        if func.attr == "get" and _is_os_environ(func.value):
            return _first_string_arg(node)
    # os.environ["X"]
    if isinstance(node, ast.Subscript) and _is_os_environ(node.value):
        key = node.slice
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            return key.value
    return None


def documented_variables(env_example: Path) -> dict[str, str]:
    variables: dict[str, str] = {}
    for line in env_example.read_text(encoding="utf-8").splitlines():
        match = ENV_LINE_RE.match(line.strip())
        if match:
            variables[match.group(1)] = match.group(2).strip()
    return variables


def run_checks(root: Path) -> list[str]:
    problems: list[str] = []

    api_dir = root / "apps" / "api"
    env_example = root / ".env.example"
    if not env_example.is_file():
        return [".env.example is missing"]

    read = env_names_read_by_code(api_dir) | vite_names_read_by_web(root / "apps" / "web")
    documented = documented_variables(env_example)

    for name in sorted(read - documented.keys()):
        problems.append(f"{name} is read by the code but missing from .env.example")
    for name in sorted(documented.keys() - read):
        problems.append(f"{name} is in .env.example but no code reads it")

    for name, value in sorted(documented.items()):
        if name.endswith(SECRET_SUFFIXES) and "EXAMPLE" not in value:
            problems.append(
                f"{name} looks secret-like but its example value is not an obvious "
                "placeholder (it must contain EXAMPLE)"
            )

    dockerfile = api_dir / "Dockerfile"
    if dockerfile.is_file():
        text = dockerfile.read_text(encoding="utf-8")
        expose = re.findall(r"^EXPOSE\s+(\d+)", text, flags=re.MULTILINE)
        ports = re.findall(r'"--port",\s*"(\d+)"', text)
        if expose != [EXPECTED_PORT]:
            problems.append(f"Dockerfile EXPOSE is {expose}, expected [{EXPECTED_PORT!r}]")
        if ports != [EXPECTED_PORT]:
            problems.append(f"Dockerfile uvicorn --port is {ports}, expected [{EXPECTED_PORT!r}]")
    else:
        problems.append("apps/api/Dockerfile is missing")

    vite = root / "apps" / "web" / "vite.config.js"
    if vite.is_file() and "outDir" in vite.read_text(encoding="utf-8"):
        problems.append("vite.config.js sets outDir; the manifest documents apps/web/dist/")

    return problems


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[3]
    problems = run_checks(root)
    if problems:
        print("Environment manifest check failed:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print("OK: .env.example matches the environment variables the code reads.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
