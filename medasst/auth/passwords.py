"""Hash Argon2id dan aturan password."""
from __future__ import annotations

import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()      # nilai bawaan argon2-cffi mengikuti RFC 9106 (Argon2id)
_DUMMY = _hasher.hash(secrets.token_urlsafe(16))

MIN_LEN, MAX_LEN = 12, 128
_UMUM = ("password", "katasandi", "qwerty", "123456", "rahasia", "medasst", "indonesia", "bismillah", "sayang")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify(stored: str | None, password: str) -> bool:
    """Tanpa hash tersimpan tetap menghitung, supaya lamanya tidak membocorkan apakah sebuah email terdaftar."""
    try:
        return _hasher.verify(stored or _DUMMY, password) and stored is not None
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(stored: str) -> bool:
    return _hasher.check_needs_rehash(stored)


def problem(password: str, email: str) -> str | None:
    """Alasan password ditolak, atau None. Panjang lebih penting daripada wajib simbol."""
    if len(password) < MIN_LEN:
        return f"Password minimal {MIN_LEN} karakter. Boleh berupa beberapa kata."
    if len(password) > MAX_LEN:
        return f"Password maksimal {MAX_LEN} karakter."
    kecil = password.lower()
    sisa = kecil
    for kata in (*_UMUM, email.lower(), email.split("@")[0].lower()):
        if len(kata) >= 4:
            sisa = sisa.replace(kata, "")
    if len(set(kecil)) < 5 or len(sisa) < 6:
        return "Password terlalu mudah ditebak. Jangan memakai kata umum atau emailmu."
    return None
