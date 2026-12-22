from __future__ import annotations

import httpx

from .base import CallRecord, ProviderError, STTOptions, STTResult, recorded, to_ms
from .http import post
from .pricing import stt_cost

MODEL = "nova-3"


class DeepgramSTT:
    name = "deepgram"

    def __init__(self, api_key: str, transport: httpx.BaseTransport | None = None):
        self._key = api_key
        self._transport = transport

    def transcribe(self, audio: bytes, mime: str, filename: str, options: STTOptions) -> STTResult:
        with recorded(CallRecord("stt", self.name, MODEL)) as call:
            if not self._key:
                raise ProviderError("NO_API_KEY", "DEEPGRAM_API_KEY belum diisi. Isi di file .env, "
                                                  "atau set DEMO_MODE=true untuk mencoba data contoh.")
            params: list[tuple[str, str]] = [
                ("model", MODEL), ("language", options.language), ("diarize", "true"), ("smart_format", "true"),
                ("punctuate", "true"), ("utterances", "true"),
                # Keluar dari Model Improvement Program: audio tidak dipakai melatih model Deepgram.
                ("mip_opt_out", "true"),
            ]
            params += [("keyterm", t) for t in options.keyterms]
            data = post("Deepgram", "https://api.deepgram.com/v1/listen", self._transport, params=params,
                        headers={"Authorization": f"Token {self._key}", "Content-Type": mime or "audio/webm"},
                        content=audio)
            try:
                meta = data.get("metadata") or {}
                call.audio_seconds = meta.get("duration")
                info = meta.get("model_info") or {}
                call.model_used = next((m["name"] for m in info.values() if m.get("name")), MODEL)
                call.cost_usd = stt_cost(self.name, MODEL, call.audio_seconds)
                utts = data["results"].get("utterances") or []
                if utts:
                    segs = [{"speaker": f"S{u.get('speaker', 0)}", "text": u["transcript"],
                             "start_ms": to_ms(u["start"]), "end_ms": to_ms(u["end"])} for u in utts]
                else:  # tanpa utterances: ambil seluruh transkrip, tanpa tanda waktu
                    text = data["results"]["channels"][0]["alternatives"][0]["transcript"]
                    segs = [{"speaker": "S0", "text": text, "start_ms": None, "end_ms": None}]
            except (KeyError, IndexError, TypeError, AttributeError):
                raise ProviderError("INVALID_OUTPUT", "Balasan Deepgram tidak dikenali.") from None
            return STTResult(segs, call)
