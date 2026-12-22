"""Menyiapkan database di komputer sendiri: `python -m medasst.db.siapkan` (atau siapkan-database.bat).

Aman dijalankan ulang: data tetap ada, hanya kata sandi role yang diganti dan struktur dinaikkan ke versi terbaru.

Tiga role dibuat supaya aplikasi tidak pernah memakai akun yang bisa melewati Row-Level Security:
- medasst_owner  : memiliki tabel, hanya untuk migrasi
- medasst_app    : dipakai aplikasi, selalu dibatasi RLS
- medasst_backup : hanya membaca, untuk pg_dump
"""
from __future__ import annotations

import getpass
import os
import re
import secrets
import sys
from pathlib import Path
from uuid import UUID

import psycopg
from psycopg import sql
from sqlalchemy import create_engine
from sqlalchemy.engine import URL, make_url

from ..config import ROOT, settings
from ..crypto import new_key
from .migrate import migrate
from .models import Facility, Organization, Unit
from .session import TenantContext, tenant_session

DATABASE = "medasst"
ROLES = {
    "medasst_owner": ("DATABASE_OWNER_URL", "NOBYPASSRLS"),
    "medasst_app": ("DATABASE_URL", "NOBYPASSRLS"),
    "medasst_backup": ("DATABASE_BACKUP_URL", "BYPASSRLS"),
}
ORG_CONTOH = UUID("00000000-0000-4000-8000-000000000001")
FASILITAS_CONTOH = UUID("00000000-0000-4000-8000-000000000002")


def tulis_env(nilai: dict[str, str], path: Path = ROOT / ".env") -> None:
    if not path.exists():
        path.write_text((ROOT / ".env.example").read_text(encoding="utf-8"), encoding="utf-8")
    isi = path.read_text(encoding="utf-8")
    for nama, v in nilai.items():
        baris = f"{nama}={v}"
        isi, n = re.subn(rf"^{nama}=.*$", lambda _, b=baris: b, isi, flags=re.M)
        if not n:
            isi = isi.rstrip("\n") + f"\n{baris}\n"
    path.write_text(isi, encoding="utf-8")


def buat_database(admin: psycopg.Connection, database: str = DATABASE) -> None:
    if not admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,)).fetchone():
        admin.execute(sql.SQL("CREATE DATABASE {} OWNER medasst_owner ENCODING 'UTF8' TEMPLATE template0").format(
            sql.Identifier(database)))
    db = sql.Identifier(database)
    admin.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(db))
    admin.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO medasst_app, medasst_backup").format(db))


def siapkan(host: str, port: int, password: str, database: str = DATABASE) -> dict[str, str]:
    """Kembalikan nilai untuk .env."""
    env: dict[str, str] = {}
    with psycopg.connect(host=host, port=port, user="postgres", password=password, dbname="postgres",
                         autocommit=True) as admin:
        if admin.info.server_version < 150000:
            raise RuntimeError("PostgreSQL minimal versi 15. Pasang versi yang lebih baru.")
        for role, (nama_env, rls) in ROLES.items():
            ada = admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
            sandi = secrets.token_urlsafe(24)
            admin.execute(sql.SQL("{} ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE {} PASSWORD {}").format(
                sql.SQL("ALTER" if ada else "CREATE"), sql.Identifier(role), sql.SQL(rls), sql.Literal(sandi)))
            env[nama_env] = URL.create("postgresql+psycopg", role, sandi, host, port, database).render_as_string(False)
        admin.execute("GRANT pg_read_all_data TO medasst_backup")
        buat_database(admin, database)
    migrate(env["DATABASE_OWNER_URL"])
    return env


def isi_contoh(owner_url: str) -> None:
    """Satu RS dan satu poli rekaan, supaya ada yang bisa dilihat di pgAdmin."""
    engine = create_engine(owner_url)
    try:
        with tenant_session(TenantContext(ORG_CONTOH), engine) as s:
            if s.get(Organization, ORG_CONTOH):
                return
            s.add(Organization(id=ORG_CONTOH, name="Organisasi Contoh"))
            s.flush()
            s.add(Facility(id=FASILITAS_CONTOH, organization_id=ORG_CONTOH, name="RS Contoh"))
            s.flush()
            s.add(Unit(organization_id=ORG_CONTOH, facility_id=FASILITAS_CONTOH, name="Poli Umum"))
    finally:
        engine.dispose()


def main() -> None:
    host, port = os.getenv("PGHOST", "127.0.0.1"), int(os.getenv("PGPORT", "5432"))
    # Setelah pemulihan, .env menunjuk ke database hasil pemulihan. Menyiapkan ulang tidak boleh memindahkannya.
    database = (make_url(settings.database_url).database if settings.database_url else None) or DATABASE
    print("Masukkan kata sandi 'postgres' yang Anda buat saat memasang PostgreSQL.")
    print("Ketikannya memang tidak terlihat. Tekan Enter setelah selesai.")
    try:
        env = siapkan(host, port, getpass.getpass("Kata sandi: "), database)
        isi_contoh(env["DATABASE_OWNER_URL"])
    except psycopg.OperationalError as e:
        pesan = str(e)
        if "password authentication failed" in pesan:
            sys.exit("Kata sandi salah. Jalankan lagi dan coba kata sandi yang lain.")
        sys.exit(f"Tidak bisa terhubung ke PostgreSQL di {host}:{port}. Pastikan layanannya menyala.\n{pesan}")
    except RuntimeError as e:
        sys.exit(str(e))
    if not settings.data_key:       # mengganti kunci membuat data terenkripsi yang lama tidak bisa dibuka
        env["DATA_KEY"] = new_key()
    tulis_env(env)
    print(f"Selesai. Database '{database}' siap dan pengaturannya tersimpan di .env.")


if __name__ == "__main__":
    main()
