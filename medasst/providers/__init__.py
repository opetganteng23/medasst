"""Penyedia STT dan LLM. Modul lain memanggil penyedia hanya lewat `get_stt()` dan `get_llm()`."""
from __future__ import annotations

from ..config import settings
from .anthropic_llm import AnthropicLLM
from .base import CallRecord, LanguageModelProvider, ProviderError, SpeechToTextProvider, STTResult
from .deepgram_stt import DeepgramSTT
from .openai_stt import OpenAISTT

__all__ = ["CallRecord", "LanguageModelProvider", "ProviderError", "STTResult", "SpeechToTextProvider",
           "get_llm", "get_stt"]


def get_stt(name: str | None = None) -> SpeechToTextProvider:
    name = name or settings.stt_provider
    if name == "deepgram":
        return DeepgramSTT(settings.deepgram_key)
    if name == "openai":
        return OpenAISTT(settings.openai_key)
    raise ProviderError("UNKNOWN_PROVIDER", f"STT_PROVIDER '{name}' tidak dikenal. Pakai deepgram atau openai.")


def get_llm() -> LanguageModelProvider:
    return AnthropicLLM(settings.anthropic_key)
