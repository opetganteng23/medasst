from __future__ import annotations

import httpx

from .base import ProviderError


def post(label: str, url: str, transport: httpx.BaseTransport | None = None, **kwargs) -> dict:
    """POST dengan galat yang aman. Isi balasan galat tidak diteruskan karena bisa memuat data pasien."""
    try:
        with httpx.Client(timeout=300, transport=transport) as client:
            r = client.post(url, **kwargs)
    except httpx.TimeoutException as e:
        raise ProviderError("TIMEOUT", f"{label} terlalu lama menjawab, coba lagi.") from e
    except httpx.HTTPError as e:
        raise ProviderError("CONNECTION", f"Tidak bisa terhubung ke {label}.") from e
    if r.status_code in (401, 403):
        raise ProviderError("AUTH", f"API key {label} ditolak.")
    if r.status_code == 429:
        raise ProviderError("RATE_LIMIT", f"Batas pemakaian {label} tercapai, coba lagi sebentar.")
    if r.status_code >= 400:
        raise ProviderError("API_ERROR", f"{label} mengembalikan galat {r.status_code}.")
    try:
        return r.json()
    except ValueError:
        raise ProviderError("INVALID_OUTPUT", f"Balasan {label} bukan JSON.") from None
