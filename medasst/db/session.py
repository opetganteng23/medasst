"""Koneksi database dan konteks tenant (MTS 12.1).

Aplikasi masuk sebagai role `medasst_app`, yang selalu dibatasi Row-Level Security. Kebijakan RLS membaca
organisasi dan fasilitas dari `set_config(..., true)`, yang hanya berlaku sampai transaksi selesai. Jadi koneksi
yang dipakai ulang tidak membawa konteks lama, dan kueri tanpa konteks tidak mengembalikan apa pun.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from uuid import UUID

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from ..config import settings


@dataclass(frozen=True)
class TenantContext:
    """Harus berasal dari sesi login yang sudah diperiksa, bukan dari isi permintaan."""
    organization_id: UUID
    facility_id: UUID | None = None     # None = pekerjaan tingkat organisasi, mis. mengelola daftar fasilitas


@lru_cache
def get_engine(url: str = "") -> Engine:
    url = url or settings.database_url
    if not url:
        raise RuntimeError("DATABASE_URL belum diisi. Jalankan siapkan-database.bat.")
    return create_engine(url, pool_pre_ping=True)


@contextmanager
def tenant_session(ctx: TenantContext, engine: Engine | None = None) -> Iterator[Session]:
    """Satu transaksi: tersimpan bila blok selesai, dibatalkan bila ada galat."""
    with Session(engine or get_engine()) as session, session.begin():
        session.execute(
            text("SELECT set_config('app.organization_id', :org, true), set_config('app.facility_id', :fac, true)"),
            {"org": str(ctx.organization_id), "fac": str(ctx.facility_id or "")})
        yield session
