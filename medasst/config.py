import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


@dataclass(frozen=True)
class Settings:
    anthropic_key: str = _env("ANTHROPIC_API_KEY")
    model_main: str = _env("CLAUDE_MODEL_MAIN", "claude-sonnet-5-5")
    model_fast: str = _env("CLAUDE_MODEL_FAST", "claude-haiku-5-5")
    stt_provider: str = _env("STT_PROVIDER", "deepgram").lower()
    deepgram_key: str = _env("DEEPGRAM_API_KEY")
    openai_key: str = _env("OPENAI_API_KEY")
    stt_language: str = _env("STT_LANGUAGE", "id")
    demo_mode: str = _env("DEMO_MODE", "auto").lower()

    @property
    def stt_key(self) -> str:
        return self.deepgram_key if self.stt_provider == "deepgram" else self.openai_key

    @property
    def demo_stt(self) -> bool:
        if self.demo_mode == "true":
            return True
        if self.demo_mode == "false":
            return False
        return not self.stt_key

    @property
    def demo_llm(self) -> bool:
        if self.demo_mode == "true":
            return True
        if self.demo_mode == "false":
            return False
        return not self.anthropic_key


settings = Settings()
