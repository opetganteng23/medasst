"""Perintah untuk admin aplikasi.

    python -m medasst.auth.cli buat-admin      -> pengguna pertama untuk sebuah organisasi
    python -m medasst.auth.cli buat-developer  -> admin aplikasi, yang membuka fitur untuk semua RS
    python -m medasst.auth.cli tautan-reset    -> tautan ganti password bila email belum diatur
    python -m medasst.auth.cli reset-mfa       -> bila ponsel admin satu-satunya hilang
"""
from __future__ import annotations

import argparse
import getpass
import sys
from uuid import UUID

from sqlalchemy import Engine, create_engine, select
from sqlalchemy.exc import IntegrityError, OperationalError

from ..config import settings
from ..db.models import Organization, User, UserRole
from ..db.session import TenantContext, lookup_session, set_local, tenant_session
from ..db.siapkan import ORG_CONTOH
from . import passwords, service
from .mailer import link

ORG_MEDASST = UUID("00000000-0000-4000-8000-0000000000ff")


def buat_developer(owner: Engine, email: str, nama: str, password: str) -> None:
    """Memakai akun pemilik tabel, karena akun aplikasi memang tidak bisa memberi hak ini."""
    with tenant_session(TenantContext(ORG_MEDASST), owner) as s:
        if not s.get(Organization, ORG_MEDASST):
            s.add(Organization(id=ORG_MEDASST, name="Medasst"))
    buat_admin(ORG_MEDASST, email, nama, password, owner, developer=True)


def buat_admin(org: UUID, email: str, nama: str, password: str, engine: Engine | None = None, *,
               developer: bool = False) -> None:
    email = service.normal_email(email)
    if "@" not in email or not nama.strip():
        raise ValueError("Email dan nama wajib diisi dengan benar.")
    if alasan := passwords.problem(password, email):
        raise ValueError(alasan)
    try:
        with tenant_session(TenantContext(org), engine) as s:
            if not s.get(Organization, org):
                raise ValueError("Organisasi tidak ditemukan. Jalankan siapkan-database.bat dulu.")
            user = User(organization_id=org, email=email, full_name=nama.strip(), status="active",
                        password_hash=passwords.hash_password(password),
                        **({"platform_admin": True} if developer else {}))
            s.add(user)
            s.flush()
            if not developer:
                s.add(UserRole(organization_id=org, user_id=user.id, role="organization_admin"))
    except IntegrityError as e:
        raise ValueError("Email itu sudah terdaftar.") from e


def reset_mfa(email: str, engine: Engine | None = None) -> bool:
    with lookup_session(engine, login_email=service.normal_email(email)) as s:
        user = s.scalar(select(User).where(User.email == service.normal_email(email)))
        if user:
            set_local(s, organization_id=user.organization_id)
            service.reset_mfa(s, user)
        return bool(user)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="perintah", required=True)
    sub.add_parser("buat-admin").add_argument("--organisasi", type=UUID, default=ORG_CONTOH)
    for nama_perintah in ("buat-developer", "tautan-reset", "reset-mfa"):
        sub.add_parser(nama_perintah)
    args = ap.parse_args()
    if not settings.database_url:
        sys.exit("Database belum disiapkan. Jalankan siapkan-database.bat.")
    try:
        email = input("Email: ")
        if args.perintah == "tautan-reset":
            token = service.request_reset(email)
            sys.exit("Email itu tidak terdaftar atau belum aktif.") if not token else print(
                f"Berikan tautan ini langsung ke pemilik akun. Berlaku 30 menit:\n{link(token)}")
            return
        if args.perintah == "reset-mfa":
            print("Verifikasi dua langkah dihapus. Daftarkan lagi saat masuk." if reset_mfa(email)
                  else "Email itu tidak terdaftar.")
            return
        nama = input("Nama lengkap: ")
        password = getpass.getpass(f"Password baru, minimal {passwords.MIN_LEN} karakter (tidak terlihat): ")
        if password != getpass.getpass("Ulangi password: "):
            raise ValueError("Kedua password tidak sama.")
        if args.perintah == "buat-developer":
            buat_developer(create_engine(settings.database_owner_url), email, nama, password)
        else:
            buat_admin(args.organisasi, email, nama, password)
        print(f"Selesai. Jalankan run.bat, lalu masuk di {settings.public_url}/masuk")
    except ValueError as e:
        sys.exit(str(e))
    except OperationalError:
        sys.exit("Tidak bisa terhubung ke database. Pastikan layanan PostgreSQL menyala.")


if __name__ == "__main__":
    main()
