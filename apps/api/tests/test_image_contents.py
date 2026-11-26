"""The container image must contain every module the application imports."""

import ast
import fnmatch
import re
from pathlib import Path

API = Path(__file__).resolve().parents[1]


def copied_files():
    names = []
    for line in (API / "Dockerfile").read_text(encoding="utf-8").splitlines():
        match = re.match(r"COPY\s+(.*)\s+\./?$", line)
        if match and not match.group(1).startswith("--"):
            names += [part for part in match.group(1).split() if part.endswith((".py", ".ini"))]
    return set(names)


def sent_to_docker():
    allowed = []
    for line in (API / ".dockerignore").read_text(encoding="utf-8").splitlines():
        if line.startswith("!"):
            allowed.append(line[1:])
    return allowed


def test_every_local_module_that_the_app_imports_is_in_the_image():
    local = {path.stem for path in API.glob("*.py")}
    needed, queue = set(), ["main.py"]
    while queue:
        name = queue.pop()
        if name in needed:
            continue
        needed.add(name)
        for node in ast.walk(ast.parse((API / name).read_text(encoding="utf-8"))):
            modules = [alias.name for alias in node.names] if isinstance(node, ast.Import) else \
                [node.module] if isinstance(node, ast.ImportFrom) and node.module else []
            queue += [f"{module.split('.')[0]}.py" for module in modules if module.split(".")[0] in local]
    missing = needed - copied_files()
    assert not missing, f"imported but not copied into the image: {sorted(missing)}"


def test_every_copied_file_is_let_through_by_dockerignore():
    allowed = sent_to_docker()
    blocked = [name for name in copied_files() if not any(fnmatch.fnmatch(name, pattern) for pattern in allowed)]
    assert not blocked, f"copied by the Dockerfile but excluded by .dockerignore: {blocked}"
