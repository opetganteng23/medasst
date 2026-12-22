"""Enkripsi kolom sensitif (NIK, kontak, rahasia MFA) dan indeks pencarian yang tidak bisa dibalik."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import settings


def new_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


def _key(purpose: str) -> bytes:
    if not settings.data_key:
        raise RuntimeError("DATA_KEY belum ada di .env. Jalankan siapkan-database.bat.")
    master = base64.urlsafe_b64decode(settings.data_key)
    if len(master) != 32:
        raise RuntimeError("DATA_KEY di .env rusak.")
    return hmac.new(master, purpose.encode(), hashlib.sha256).digest()


def encrypt(value: str | None, org: UUID, field: str) -> str | None:
    """`org` dan `field` ikut dikunci: nilai yang disalin ke organisasi atau kolom lain tidak bisa dibuka."""
    if not value:
        return None
    nonce = secrets.token_bytes(12)
    data = AESGCM(_key("enc")).encrypt(nonce, value.encode(), f"{org}:{field}".encode())
    return "v1:" + base64.b64encode(nonce + data).decode()


def decrypt(value: str | None, org: UUID, field: str) -> str | None:
    if not value:
        return None
    data = base64.b64decode(value.removeprefix("v1:"))
    return AESGCM(_key("enc")).decrypt(data[:12], data[12:], f"{org}:{field}".encode()).decode()


def encrypt_bytes(data: bytes, context: str) -> bytes:
    """Untuk berkas rekaman. `context` harus sama persis saat dibuka, jadi berkas tidak bisa ditukar tempatnya."""
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(_key("audio")).encrypt(nonce, data, context.encode())


def decrypt_bytes(data: bytes, context: str) -> bytes:
    return AESGCM(_key("audio")).decrypt(data[:12], data[12:], context.encode())


def blind_index(value: str, org: UUID, field: str) -> str:
    return hmac.new(_key("index"), f"{org}:{field}:{value}".encode(), hashlib.sha256).hexdigest()
