"""Penyimpanan rekaman (MTS 6.9): potongan terenkripsi di folder server, terpisah per organisasi.

Potongan yang sudah sampai tidak perlu dikirim ulang saat jaringan putus. Di cloud, modul ini diganti dengan object
storage tanpa mengubah pemakainya.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from uuid import UUID, uuid4

from . import crypto
from .config import settings

MAX_CHUNK = 5 * 1024 * 1024
MAX_CHUNKS = 2000
MAX_TOTAL = 100 * 1024 * 1024       # lebih dari 60 menit rekaman suara


def _folder(org: UUID, recording_id: UUID) -> Path:
    return settings.audio_dir / str(org) / str(recording_id)


def _context(org: UUID, recording_id: UUID, index: int) -> str:
    return f"{org}:{recording_id}:{index}"


def save(org: UUID, recording_id: UUID, index: int, data: bytes) -> None:
    folder = _folder(org, recording_id)
    folder.mkdir(parents=True, exist_ok=True)
    sementara = folder / f".{uuid4().hex}"
    sementara.write_bytes(crypto.encrypt_bytes(data, _context(org, recording_id, index)))
    os.replace(sementara, folder / f"{index:05d}")      # potongan setengah jadi tidak pernah terlihat


def received(org: UUID, recording_id: UUID) -> dict[int, int]:
    """Nomor potongan yang sudah diterima dan ukurannya."""
    folder = _folder(org, recording_id)
    if not folder.exists():
        return {}
    return {int(f.name): f.stat().st_size - 28 for f in sorted(folder.iterdir()) if f.name.isdigit()}


def load(org: UUID, recording_id: UUID, chunks: int) -> bytes:
    folder = _folder(org, recording_id)
    return b"".join(crypto.decrypt_bytes((folder / f"{i:05d}").read_bytes(), _context(org, recording_id, i))
                    for i in range(chunks))


def delete(org: UUID, recording_id: UUID) -> None:
    folder = _folder(org, recording_id)
    if folder.exists():
        shutil.rmtree(folder)
