"""Tarif untuk memperkirakan biaya. Periksa ulang saat tarif penyedia berubah.

Claude: US$ per 1 juta token, tarif API Anthropic per 10 Desember 2026.
Deepgram: US$ per menit, pay-as-you-go per 21 Desember 2026 (nova-3 + diarization + keyterm).
"""
from __future__ import annotations

PRICES_AS_OF = "2026-12-21"

# model: (masuk, keluar, baca cache, tulis cache 5 menit)
CLAUDE = {
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
}
HAIKU_55_SHORT = (0.10, 0.50)     # prompt sampai 100 ribu token
HAIKU_55_LONG = (0.50, 2.50)
STT_PER_MINUTE = {
    ("deepgram", "nova-3"): 0.0048 + 0.0020 + 0.0013,
}


def claude_cost(model: str, inp: int, out: int, cache_read: int, cache_write: int) -> float | None:
    if model == "claude-haiku-5-5":
        total_in = inp + cache_read + cache_write
        p_in, p_out = HAIKU_55_SHORT if total_in <= 100_000 else HAIKU_55_LONG
        prices = (p_in, p_out, p_in * 0.1, p_in * 1.25)
    elif model in CLAUDE:
        prices = CLAUDE[model]
    else:
        return None
    return round(sum(n * p for n, p in zip((inp, out, cache_read, cache_write), prices, strict=True)) / 1e6, 6)


def stt_cost(provider: str, model: str, seconds: float | None) -> float | None:
    rate = STT_PER_MINUTE.get((provider, model))
    return None if rate is None or seconds is None else round(rate * seconds / 60, 6)
