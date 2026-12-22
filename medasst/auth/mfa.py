"""Kode sekali pakai dari aplikasi autentikator (TOTP, RFC 6238)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import secrets
import time
from urllib.parse import quote

import segno

STEP = 30


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code(secret: str, step: int) -> str:
    h = hmac.new(base64.b32decode(secret), step.to_bytes(8, "big"), hashlib.sha1).digest()
    i = h[-1] & 15
    return f"{(int.from_bytes(h[i:i + 4], 'big') & 0x7FFFFFFF) % 1_000_000:06d}"


def match(secret: str, given: str, last_step: int | None, now: float | None = None) -> int | None:
    """Langkah waktu yang cocok, dengan toleransi satu langkah. Kode yang sudah dipakai tidak berlaku lagi."""
    sekarang = int((now if now is not None else time.time()) // STEP)
    return next((s for s in (sekarang, sekarang - 1, sekarang + 1)
                 if s > (last_step or 0) and hmac.compare_digest(code(secret, s).encode(), given.encode())), None)


def uri(secret: str, email: str) -> str:
    return f"otpauth://totp/Medasst:{quote(email)}?secret={secret}&issuer=Medasst"


def qr_svg(text: str) -> str:
    out = io.BytesIO()
    segno.make(text, error="m").save(out, kind="svg", scale=5, xmldecl=False, svgns=True)
    return out.getvalue().decode()


def new_recovery_codes() -> list[str]:
    return [f"{secrets.token_hex(3)}-{secrets.token_hex(3)}" for _ in range(8)]
