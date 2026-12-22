import pytest
from fastapi.testclient import TestClient

from medasst import main
from medasst.config import settings


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    """Uji tidak boleh memakai .env pengembang, memanggil API asli, atau menulis ke rekam_medis/."""
    for key in ("anthropic_key", "deepgram_key", "openai_key"):
        monkeypatch.setattr(settings, key, "")
    monkeypatch.setattr(settings, "stt_provider", "deepgram")
    monkeypatch.setattr(settings, "demo_mode", "false")
    monkeypatch.setattr(main, "RECORDS", tmp_path / "rekam_medis")


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", "true")


@pytest.fixture
def client():
    return TestClient(main.app)
