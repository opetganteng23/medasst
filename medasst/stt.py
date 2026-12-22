"""Transkripsi: memilih penyedia, lalu merapikan segmen dan memberi ID."""
from __future__ import annotations

import re
from pathlib import Path

from . import vocab
from .config import settings
from .providers import CallRecord, ProviderError, get_stt
from .providers.base import STTOptions

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
UNKNOWN = "SPEAKER_UNKNOWN"


def mmss(ms: int | None) -> str:
    if ms is None:
        return ""
    sec = ms // 1000
    return f"{sec // 60:02d}:{sec % 60:02d}"


def _merge(segments: list[dict], max_gap_ms: int = 1000) -> list[dict]:
    """Gabungkan segmen berurutan dari pembicara yang sama bila jedanya pendek
    (jeda panjang dipertahankan supaya setiap bukti punya tanda waktu yang tepat)."""
    merged: list[dict] = []
    for s in segments:
        text = (s.get("text") or "").strip()
        if not text:
            continue
        prev = merged[-1] if merged else None
        if (prev and prev["speaker"] == s["speaker"]
                and (s["start_ms"] is None or prev["end_ms"] is None or s["start_ms"] - prev["end_ms"] <= max_gap_ms)):
            prev["text"] += " " + text
            prev["end_ms"] = s["end_ms"]
        else:
            merged.append({**s, "text": text})
    return merged


def _number(segments: list[dict]) -> list[dict]:
    return [{"id": f"seg-{i}", **s} for i, s in enumerate(segments, 1)]


_LINE = re.compile(r"^\[?(?:(\d{1,3}):(\d{2}))?\]?\s*([A-Za-z0-9_]{1,20})\s*:\s*(.*)$")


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
            start = (int(m.group(1)) * 60 + int(m.group(2))) * 1000 if m.group(1) else None
            segs.append({"speaker": m.group(3), "text": m.group(4), "start_ms": start, "end_ms": start})
        elif segs:
            segs[-1]["text"] += " " + line
        else:
            segs.append({"speaker": "S0", "text": line, "start_ms": None, "end_ms": None})
    return _number([s for s in segs if s["text"].strip()])


def demo_transcript(kind: str) -> list[dict]:
    """kind = 'triase' atau 'konsultasi'."""
    return parse_text_transcript((SAMPLES / f"{kind}.txt").read_text(encoding="utf-8"))


def transcribe(audio: bytes, mime: str, filename: str) -> tuple[list[dict], CallRecord]:
    options = STTOptions(language=settings.stt_language, keyterms=vocab.keyterms())
    result = get_stt().transcribe(audio, mime, filename, options)
    segments = _number(_merge(result.segments))
    if not segments:
        raise ProviderError("EMPTY_TRANSCRIPT", "Tidak ada ucapan yang terdengar di rekaman. Rekam ulang.", result.call)
    return segments, result.call


def to_text(segments: list[dict], roles: dict[str, str] | None = None) -> str:
    """Baris untuk Claude: '[seg-3] [00:07] PASIEN (S1): teks'."""
    out = []
    for s in segments:
        label = s["speaker"] if roles is None else f"{(roles.get(s['speaker']) or UNKNOWN).upper()} ({s['speaker']})"
        t = mmss(s.get("start_ms"))
        out.append(f"[{s['id']}] " + (f"[{t}] " if t else "") + f"{label}: {s['text']}")
    return "\n".join(out)
