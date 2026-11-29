import failure_explainer as fx


class FakeLogs:
    def __init__(self, pages):
        self.pages, self.calls = pages, []
    def __enter__(self):
        return self
    def __exit__(self, *_):
        pass
    def filter_log_events(self, **params):
        self.calls.append(params)
        return self.pages[len(self.calls) - 1]


def test_build_log_tail_reads_the_builds_stream_redacted(monkeypatch):
    monkeypatch.setenv("MONITORING_PREVIEW_BUILD_LOG_GROUP", "/livefolio/test/preview-builds")
    monkeypatch.setenv("MONITORING_AWS_REGION", "us-east-1")
    logs = FakeLogs([{"events": [{"message": "Step 1/5 : FROM node:20"}], "nextToken": "n"},
                     {"events": [{"message": "npm ERR! missing script: build"}, {"message": "   "}]}])
    monkeypatch.setattr(fx, "monitoring_client", lambda service: logs)
    lines = fx.build_log_tail("livefolio-dev-previews-build:1234-abcd")
    assert lines == ["Step 1/5 : FROM node:20", "npm ERR! missing script: build"]
    assert logs.calls[0]["logStreamNames"] == ["build/1234-abcd"]


def test_build_log_tail_is_empty_when_not_configured(monkeypatch):
    monkeypatch.delenv("MONITORING_PREVIEW_BUILD_LOG_GROUP", raising=False)
    assert fx.build_log_tail("x:y") == []


def test_parse_joins_why_and_fix():
    assert fx.parse('ok {"why": "npm has no build script.", "fix": "Add a build script to package.json."}') == \
        "npm has no build script. To fix it: Add a build script to package.json."
    assert fx.parse('{"why": "x"}') is None and fx.parse("no json") is None


def test_explain_falls_back_to_none(monkeypatch):
    monkeypatch.delenv("IMAGE_ALT_TEXT_REGION", raising=False)
    assert fx.explain("build", ["line"], {}) is None
    monkeypatch.setenv("IMAGE_ALT_TEXT_REGION", "us-east-1")
    assert fx.explain("build", [], {}) is None

    class Broken:
        def converse(self, **_):
            raise KeyError("boom")
    monkeypatch.setattr(fx, "_bedrock", lambda: Broken())
    assert fx.explain("build", ["line"], {"containerPort": 8000}) is None

    class Good:
        def converse(self, **request):
            assert "port (8000)" in request["messages"][0]["content"][0]["text"]
            return {"output": {"message": {"content": [{"text": '{"why": "Port 3000 is used.", "fix": "Set the port to 3000."}'}]}}}
    monkeypatch.setattr(fx, "_bedrock", lambda: Good())
    assert fx.explain("build", ["line"], {"containerPort": 8000}) == "Port 3000 is used. To fix it: Set the port to 3000."
