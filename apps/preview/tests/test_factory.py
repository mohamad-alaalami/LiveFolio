import pytest

from livefolio_preview.factory import create_service


def test_factory_defaults_to_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LIVEFOLIO_PREVIEW_BACKEND", raising=False)
    assert create_service().__class__.__name__ == "PreviewService"


def test_aws_factory_requires_table_and_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIVEFOLIO_PREVIEW_BACKEND", "aws")
    monkeypatch.delenv("LIVEFOLIO_PREVIEW_TABLE", raising=False)
    monkeypatch.delenv("LIVEFOLIO_DEPLOYMENT_QUEUE_URL", raising=False)
    with pytest.raises(RuntimeError, match="LIVEFOLIO_PREVIEW_TABLE"):
        create_service()
