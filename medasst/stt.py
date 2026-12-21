"""Speech-to-text dengan diarization (pemisahan pembicara).

Penyedia:
- deepgram : model nova-3, bahasa Indonesia, diarize, keyterm prompting (disarankan)
- openai   : gpt-4o-transcribe-diarize (response_format=diarized_json)
- demo     : transkrip contoh dari folder samples/ (tanpa API key)
"""
from __future__ import annotations

import re
from pathlib import Path

import httpx

from . import vocab
from .config import settings

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


class STTError(RuntimeError):
    pass


def mmss(sec: float | None) -> str:
    if sec is None:
        return ""
    sec = int(sec)
    return f"{sec // 60:02d}:{sec % 60:02d}"


def _merge(segments: list[dict], max_gap: float = 1.0) -> list[dict]:
    """Gabungkan segmen berurutan dari pembicara yang sama bila jedanya pendek
    (jeda panjang dipertahankan supaya setiap bukti punya tanda waktu yang tepat)."""
    merged: list[dict] = []
    for s in segments:
        text = (s.get("text") or "").strip()
        if not text:
            continue
        start = s.get("start")
        if (merged and merged[-1]["speaker"] == s["speaker"]
                and (start is None or merged[-1]["end"] is None or start - merged[-1]["end"] <= max_gap)):
            merged[-1]["text"] += " " + text
            merged[-1]["end"] = s.get("end", merged[-1]["end"])
        else:
            merged.append({"speaker": s["speaker"], "text": text,
                           "start": start, "end": s.get("end")})
    return merged


def _deepgram(audio: bytes, mime: str) -> list[dict]:
    params: list[tuple[str, str]] = [
        ("model", "nova-3"),
        ("language", settings.stt_language),
        ("diarize", "true"),
        ("smart_format", "true"),
        ("punctuate", "true"),
        ("utterances", "true"),
        # Keluar dari Model Improvement Program: audio tidak dipakai melatih model Deepgram.
        ("mip_opt_out", "true"),
    ]
    params += [("keyterm", t) for t in vocab.keyterms()]
    r = httpx.post(
        "https://api.deepgram.com/v1/listen",
        params=params,
        headers={"Authorization": f"Token {settings.deepgram_key}", "Content-Type": mime or "audio/webm"},
        content=audio,
        timeout=300,
    )
    if r.status_code >= 400:
        raise STTError(f"Deepgram error {r.status_code}: {r.text[:300]}")
    data = r.json()
    utts = data.get("results", {}).get("utterances") or []
    if not utts:  # fallback: tanpa utterances, ambil seluruh transkrip
        alt = data["results"]["channels"][0]["alternatives"][0]
        return [{"speaker": "S0", "text": alt.get("transcript", ""), "start": 0.0, "end": 0.0}]
    return _merge([{"speaker": f"S{u.get('speaker', 0)}", "text": u.get("transcript", ""),
                    "start": u.get("start", 0.0), "end": u.get("end", 0.0)} for u in utts])


def _openai(audio: bytes, mime: str, filename: str) -> list[dict]:
    r = httpx.post(
        "https://api.openai.com/v1/audio/transcriptions",
        headers={"Authorization": f"Bearer {settings.openai_key}"},
        data={"model": "gpt-4o-transcribe-diarize", "response_format": "diarized_json",
              "chunking_strategy": "auto", "language": settings.stt_language},
        files={"file": (filename or "audio.webm", audio, mime or "audio/webm")},
        timeout=300,
    )
    if r.status_code >= 400:
        raise STTError(f"OpenAI error {r.status_code}: {r.text[:300]}")
    data = r.json()
    segs = data.get("segments") or []
    if not segs:
        return [{"speaker": "S0", "text": data.get("text", ""), "start": 0.0, "end": 0.0}]
    return _merge([{"speaker": f"S{s.get('speaker', 'A')}", "text": s.get("text", ""),
                    "start": s.get("start", 0.0), "end": s.get("end", 0.0)} for s in segs])


def demo_transcript(kind: str) -> list[dict]:
    """kind = 'triase' atau 'konsultasi'. Format file: 'S0: teks' per baris."""
    path = SAMPLES / f"{kind}.txt"
    return parse_text_transcript(path.read_text(encoding="utf-8"))


_LINE = re.compile(r"^\[?(?:(\d{1,2}):(\d{2}))?\]?\s*([A-Za-z0-9_]{1,20})\s*:\s*(.*)$")


def parse_text_transcript(text: str) -> list[dict]:
    """Terima transkrip tempelan. Format per baris: '[00:07] PASIEN: teks' atau 'S0: teks'
    (tanda waktu opsional). Baris tanpa label disambung ke pembicara sebelumnya."""
    segs: list[dict] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = _LINE.match(line)
        if m:
            start = int(m.group(1)) * 60 + int(m.group(2)) if m.group(1) else None
            segs.append({"speaker": m.group(3), "text": m.group(4), "start": start, "end": start})
        elif segs:
            segs[-1]["text"] += " " + line
        else:
            segs.append({"speaker": "S0", "text": line, "start": None, "end": None})
    return [s for s in segs if s["text"].strip()]


def transcribe(audio: bytes, mime: str, filename: str, kind: str) -> tuple[list[dict], str]:
    """Kembalikan (segmen, nama_penyedia)."""
    if settings.demo_stt:
        return demo_transcript(kind), "demo"
    if settings.stt_provider == "openai":
        return _openai(audio, mime, filename), "openai"
    return _deepgram(audio, mime), "deepgram"


def to_text(segments: list[dict], roles: dict[str, str] | None = None) -> str:
    """Baris untuk Claude: '[00:07] PASIEN (S1): teks'."""
    roles = roles or {}
    out = []
    for s in segments:
        sp = s["speaker"]
        label = f"{roles[sp].upper()} ({sp})" if roles.get(sp) else sp
        t = mmss(s.get("start"))
        out.append(f"[{t}] {label}: {s['text']}" if t else f"{label}: {s['text']}")
    return "\n".join(out)
