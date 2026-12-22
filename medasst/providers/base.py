"""Kontrak penyedia dan catatan setiap panggilan."""
from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from typing import Protocol

from pydantic import BaseModel

log = logging.getLogger("medasst.ai")


@dataclass
class CallRecord:
    """Metadata satu panggilan AI. Tidak pernah memuat audio, transkrip, prompt, atau hasil."""
    task: str
    provider: str
    model_requested: str
    model_used: str | None = None        # model yang benar-benar menjawab
    prompt_version: str | None = None
    status: str = "ok"                   # "ok" atau kode galat
    duration_ms: int = 0
    audio_seconds: float | None = None
    input_tokens: int | None = None      # tanpa token cache
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    cost_usd: float | None = None        # perkiraan; None bila tarifnya tidak diketahui

    def as_dict(self) -> dict:
        return asdict(self)


class ProviderError(RuntimeError):
    """Pesan aman ditampilkan ke pengguna: tidak memuat isi balasan penyedia."""

    def __init__(self, code: str, message: str, call: CallRecord | None = None):
        super().__init__(message)
        self.code = code
        self.call = call


@dataclass
class STTResult:
    segments: list[dict]                 # {speaker, text, start_ms, end_ms}
    call: CallRecord


@dataclass
class STTOptions:
    language: str = "id"
    keyterms: list[str] = field(default_factory=list)


class SpeechToTextProvider(Protocol):
    def transcribe(self, audio: bytes, mime: str, filename: str, options: STTOptions) -> STTResult: ...


class LanguageModelProvider(Protocol):
    def generate_structured(self, *, task: str, model: str, prompt_version: str, system: str, user: str,
                            schema: type[BaseModel], effort: str) -> tuple[BaseModel, CallRecord]: ...


@contextmanager
def recorded(call: CallRecord) -> Iterator[CallRecord]:
    """Ukur durasi, catat status, dan tulis satu baris log, baik berhasil maupun gagal."""
    t0 = time.monotonic()
    try:
        yield call
    except ProviderError as e:
        call.status = e.code
        e.call = call
        raise
    except Exception:
        call.status = "UNEXPECTED"
        raise
    finally:
        call.duration_ms = round((time.monotonic() - t0) * 1000)
        log.info(json.dumps(call.as_dict()))


def to_ms(sec: float | None) -> int | None:
    return None if sec is None else round(sec * 1000)
