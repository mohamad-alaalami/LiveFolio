"""Unit tests for the Lumi helpers; integration tests in test_database.py."""
import pytest

import lumi


def test_clean_strips_quotes_and_prefaces():
    assert lumi._clean('"Here is the rewritten text: Hello there."', 500) == "Hello there."
    assert lumi._clean('Sure! A short bio.', 500) == "A short bio."
    assert lumi._clean("   “Hello”   ", 500) == "Hello"
    assert lumi._clean("x" * 1000, 50) == "x" * 50


def test_one_line_joins_whitespace_and_trims_quotes():
    assert lumi._one_line('  "Builds things  that work."  ', 500) == "Builds things that work."


def test_field_name_mapping():
    assert lumi._field_name("about") == "bio"
    assert lumi._field_name("project_description") == "project description"
    with pytest.raises(KeyError):
        lumi._field_name("unknown")


def test_github_readme_rejects_non_github_urls(monkeypatch):
    monkeypatch.setattr(lumi, "urlopen", lambda *_, **__: pytest.fail("should not call out"))
    assert lumi._github_readme("https://example.com/me/repo", None) is None
    assert lumi._github_readme("not a url", None) is None


class FakeReadmeResponse:
    def __init__(self, body: bytes):
        self._body = body
    def read(self):
        return self._body
    def __enter__(self):
        return self
    def __exit__(self, *_):
        pass


def test_github_readme_decodes_raw_and_base64(monkeypatch):
    seen = {}
    def fake(request, timeout):
        seen["headers"] = dict(request.header_items())
        return FakeReadmeResponse(b"# Taskline\n\nA task board.")
    monkeypatch.setattr(lumi, "urlopen", fake)
    text = lumi._github_readme("https://github.com/joe/taskline", "ghp_x")
    assert "A task board" in text
    assert seen["headers"].get("Authorization") == "Bearer ghp_x"
    # base64 JSON fallback path
    import base64, json as _json
    body = _json.dumps({"encoding": "base64", "content": base64.b64encode(b"# Hi").decode()}).encode()
    monkeypatch.setattr(lumi, "urlopen", lambda *_, **__: FakeReadmeResponse(body))
    assert lumi._github_readme("https://github.com/joe/taskline", None) == "# Hi"


def test_parse_check_keeps_short_clean_items():
    reply = 'Here: {"good": ["Dockerfile found", ""], "fix": [{"problem": "Port 3000 in code", "fix": "Set the port to 3000"}, "junk"]}'
    assert lumi._parse_check(reply) == {"good": ["Dockerfile found"], "fix": [{"problem": "Port 3000 in code", "fix": "Set the port to 3000"}]}
    with pytest.raises(ValueError):
        lumi._parse_check('{"good": [], "fix": []}')


def test_repo_snapshot_reads_the_dockerfile_and_key_files(monkeypatch):
    calls = []
    def fake(url, token, raw=False):
        calls.append(url)
        if "/git/trees/" in url:
            return {"tree": [{"type": "blob", "path": p} for p in ("Dockerfile", "package.json", "src/app.js", "db/seed.js", "data.sqlite")]}
        return "FROM node:20-slim" if url.split("/contents/")[1].startswith("Dockerfile") else "content"
    monkeypatch.setattr(lumi, "_github_get", fake)
    snap = lumi.repo_snapshot("https://github.com/joe/taskline", "demo", "Dockerfile", None)
    assert snap["dockerfile_found"] and snap["files"]["Dockerfile"] == "FROM node:20-slim"
    assert set(snap["files"]) == {"Dockerfile", "package.json", "db/seed.js", "data.sqlite"}
    assert snap["files"]["data.sqlite"].startswith("(binary")
    assert lumi.repo_snapshot("https://gitlab.com/joe/x", "main", "Dockerfile", None) is None


def test_port_check_is_decided_in_code():
    assert lumi.port_check("FROM node\nEXPOSE 3000\n", 3000)["good"] == "Port 3000 matches the Dockerfile."
    mismatch = lumi.port_check("FROM node\nexpose 3000/tcp\n", 8000)
    assert "Set Container port to 3000" in mismatch["fix"]["fix"]
    assert "fix" not in lumi.port_check("FROM node\n", 8000)
    merged = lumi.merge_port(mismatch, {"good": ["Port matches", "Health route exists"],
                                        "fix": [{"problem": "Port wrong", "fix": "x"}, {"problem": "Empty tables", "fix": "Seed data"}]})
    assert merged["good"] == ["Health route exists"]
    assert [f["problem"] for f in merged["fix"]] == [mismatch["fix"]["problem"], "Empty tables"]


def test_parse_check_drops_filler():
    reply = '{"good": ["Dockerfile found"], "fix": [{"problem": "No database usage", "fix": "None needed, but consider SQLite if needed."}]}'
    assert lumi._parse_check(reply) == {"good": ["Dockerfile found"], "fix": []}


def test_parse_check_drops_guesses():
    reply = '{"good": ["The Dockerfile builds the app."], "fix": [{"problem": "Health path may not return 200", "fix": "Check it"}]}'
    assert lumi._parse_check(reply)["fix"] == []
