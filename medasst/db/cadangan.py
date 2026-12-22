"""Cadangan dan pemulihan.

    python -m medasst.db.cadangan buat               -> cadangan/medasst-<waktu>.dump
    python -m medasst.db.cadangan pulihkan <berkas>  -> database BARU; database yang sedang dipakai tidak disentuh
"""
from __future__ import annotations

import argparse
import getpass
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg import sql
from sqlalchemy.engine import URL, make_url

from ..config import ROOT, settings
from .siapkan import ROLES, buat_database, tulis_env

FOLDER = ROOT / "cadangan"


def alat(nama: str) -> str:
    """Cari pg_dump/pg_restore di PATH, lalu di folder pemasangan Windows (versi terbaru dulu)."""
    if ketemu := shutil.which(nama):
        return ketemu
    dasar = Path(os.getenv("ProgramFiles", r"C:\Program Files")) / "PostgreSQL"
    versi = sorted((p for p in dasar.glob("*") if p.name.isdigit()), key=lambda p: int(p.name), reverse=True)
    for p in versi:
        if (exe := p / "bin" / f"{nama}.exe").exists():
            return str(exe)
    raise RuntimeError(f"{nama} tidak ditemukan. Pastikan PostgreSQL terpasang di komputer ini.")


def _jalankan(nama: str, url: URL, *arg: str) -> None:
    hasil = subprocess.run(
        [alat(nama), "-h", url.host, "-p", str(url.port), "-U", url.username, "-w", *arg],
        env={**os.environ, "PGPASSWORD": url.password or ""}, capture_output=True, text=True, errors="replace")
    if hasil.returncode:
        raise RuntimeError(f"{nama} gagal:\n{hasil.stderr.strip()}")


def buat(backup_url: str, folder: Path = FOLDER) -> Path:
    url = make_url(backup_url)
    folder.mkdir(parents=True, exist_ok=True)
    tujuan = folder / f"medasst-{datetime.now():%Y%m%d-%H%M%S}.dump"
    sementara = tujuan.with_suffix(".sebagian")     # cadangan yang terputus tidak terlihat seperti cadangan jadi
    try:
        _jalankan("pg_dump", url, "-d", url.database, "-Fc", "-f", str(sementara))
        sementara.replace(tujuan)
    finally:
        sementara.unlink(missing_ok=True)
    return tujuan


def pulihkan(berkas: Path, admin: URL) -> str:
    """Pulihkan ke database baru dan kembalikan namanya."""
    if not berkas.is_file():
        raise RuntimeError(f"Berkas tidak ditemukan: {berkas}")
    nama = f"medasst_pulih_{datetime.now():%Y%m%d_%H%M%S}"
    dsn = {"host": admin.host, "port": admin.port, "user": admin.username, "password": admin.password}
    with psycopg.connect(**dsn, dbname="postgres", autocommit=True) as c:
        buat_database(c, nama)
        try:
            _jalankan("pg_restore", admin, "-d", nama, "--exit-on-error", "--single-transaction", str(berkas))
        except RuntimeError:
            c.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(nama)))
            raise
    return nama


def isi_database(admin: URL, database: str) -> dict[str, int]:
    with psycopg.connect(host=admin.host, port=admin.port, user=admin.username, password=admin.password,
                         dbname=database) as c:
        tabel = [r[0] for r in c.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'alembic_version' "
            "ORDER BY 1")]
        return {t: c.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(t))).fetchone()[0]
                for t in tabel}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="perintah", required=True)
    sub.add_parser("buat")
    sub.add_parser("pulihkan").add_argument("berkas", type=Path)
    args = ap.parse_args()
    if not settings.database_backup_url:
        sys.exit("Database belum disiapkan. Jalankan siapkan-database.bat.")
    try:
        if args.perintah == "buat":
            hasil = buat(settings.database_backup_url)
            print(f"Cadangan tersimpan: {hasil}\nSalin berkas ini ke tempat lain, mis. hard disk eksternal.")
            return
        sekarang = make_url(settings.database_backup_url)
        admin = URL.create("postgresql", "postgres", getpass.getpass("Kata sandi 'postgres': "),
                           sekarang.host, sekarang.port)
        nama = pulihkan(args.berkas, admin)
        print(f"Dipulihkan ke database baru '{nama}'. Isinya:")
        for tabel, jumlah in isi_database(admin, nama).items():
            print(f"  {tabel}: {jumlah} baris")
        if input("Pakai database ini mulai sekarang? Database lama tetap disimpan. (y/t): ").strip().lower() == "y":
            isi_env = (ROOT / ".env").read_text(encoding="utf-8")
            tulis_env({n: re.sub(r"/[^/]*$", f"/{nama}", re.search(rf"^{n}=(.*)$", isi_env, re.M)[1])
                       for n, _ in ROLES.values()})
            print("Pengaturan di .env sudah diganti. Jalankan ulang aplikasinya.")
    except (RuntimeError, psycopg.OperationalError) as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
