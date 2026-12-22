from __future__ import annotations

import httpx

from .base import CallRecord, ProviderError, STTOptions, STTResult, recorded, to_ms
from .http import post
from .pricing import stt_cost

MODEL = "gpt-4o-transcribe-diarize"


class OpenAISTT:
    name = "openai"

    def __init__(self, api_key: str, transport: httpx.BaseTransport | None = None):
        self._key = api_key
        self._transport = transport

    def transcribe(self, audio: bytes, mime: str, filename: str, options: STTOptions) -> STTResult:
        with recorded(CallRecord("stt", self.name, MODEL)) as call:
            if not self._key:
                raise ProviderError("NO_API_KEY", "OPENAI_API_KEY belum diisi. Isi di file .env, "
                                                  "atau set DEMO_MODE=true untuk mencoba data contoh.")
            data = post("OpenAI", "https://api.openai.com/v1/audio/transcriptions", self._transport,
                        headers={"Authorization": f"Bearer {self._key}"},
                        data={"model": MODEL, "response_format": "diarized_json", "chunking_strategy": "auto",
                              "language": options.language},
                        files={"file": (filename or "audio.webm", audio, mime or "audio/webm")})
            try:
                call.model_used = data.get("model") or MODEL
                call.audio_seconds = data.get("duration")
                call.cost_usd = stt_cost(self.name, MODEL, call.audio_seconds)
                if data.get("segments"):
                    segs = [{"speaker": f"S{s.get('speaker', 'A')}", "text": s["text"],
                             "start_ms": to_ms(s["start"]), "end_ms": to_ms(s["end"])} for s in data["segments"]]
                else:
                    segs = [{"speaker": "S0", "text": data["text"], "start_ms": None, "end_ms": None}]
            except (KeyError, TypeError, AttributeError):
                raise ProviderError("INVALID_OUTPUT", "Balasan OpenAI tidak dikenali.") from None
            return STTResult(segs, call)
