import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


@dataclass
class Settings:
    anthropic_key: str = _env("ANTHROPIC_API_KEY")
    model_main: str = _env("CLAUDE_MODEL_MAIN", "claude-sonnet-5-5")
    model_fast: str = _env("CLAUDE_MODEL_FAST", "claude-haiku-5-5")
    stt_provider: str = _env("STT_PROVIDER", "deepgram").lower()
    deepgram_key: str = _env("DEEPGRAM_API_KEY")
    openai_key: str = _env("OPENAI_API_KEY")
    stt_language: str = _env("STT_LANGUAGE", "id")
    database_url: str = _env("DATABASE_URL")              # dipakai aplikasi; dibatasi RLS
    database_owner_url: str = _env("DATABASE_OWNER_URL")  # hanya untuk migrasi
    database_backup_url: str = _env("DATABASE_BACKUP_URL")  # hanya untuk cadangan
    demo_mode: str = _env("DEMO_MODE", "false").lower()

    @property
    def demo(self) -> bool:
        """Data contoh hanya dipakai bila diminta tegas. Kunci API yang kosong menghasilkan galat,
        bukan data contoh, supaya catatan contoh tidak pernah tertukar dengan catatan pasien."""
        return self.demo_mode == "true"


settings = Settings()
