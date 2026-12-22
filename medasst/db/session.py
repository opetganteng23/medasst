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
    facility_ids: tuple[UUID, ...] = ()  # fasilitas yang data pasiennya boleh dilihat. Kosong = tidak ada


@lru_cache
def _engine(url: str) -> Engine:
    return create_engine(url, pool_pre_ping=True)


def get_engine(url: str = "") -> Engine:
    url = url or settings.database_url
    if not url:
        raise RuntimeError("DATABASE_URL belum diisi. Jalankan siapkan-database.bat.")
    return _engine(url)


def set_local(session: Session, **nilai: object) -> None:
    """Isi pengaturan `app.*` yang dibaca kebijakan RLS. Hilang sendiri saat transaksi selesai."""
    for nama, v in nilai.items():
        session.execute(text("SELECT set_config(:n, :v, true)"), {"n": f"app.{nama}", "v": str(v or "")})


@contextmanager
def lookup_session(engine: Engine | None = None, **kunci: str) -> Iterator[Session]:
    """Transaksi sebelum organisasi diketahui, mis. saat login. RLS hanya membuka baris yang cocok persis dengan
    `kunci` (email login, hash token), bukan seluruh tabel."""
    with Session(engine or get_engine()) as session, session.begin():
        set_local(session, **kunci)
        yield session


@contextmanager
def tenant_session(ctx: TenantContext, engine: Engine | None = None) -> Iterator[Session]:
    """Satu transaksi: tersimpan bila blok selesai, dibatalkan bila ada galat."""
    with Session(engine or get_engine()) as session, session.begin():
        set_local(session, organization_id=ctx.organization_id, facility_id=ctx.facility_id,
                  facility_ids=",".join(map(str, ctx.facility_ids)))
        yield session
