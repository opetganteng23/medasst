"""Isi data contoh: `python -m medasst.db.simulasi` (atau isi-simulasi.bat).

Satu RS, dua poli, dan satu akun untuk setiap role yang dipakai R1. Hanya menyentuh Organisasi Contoh. Aman
dijalankan ulang: akun yang sama mendapat password baru.
"""
from __future__ import annotations

import secrets
import sys
from datetime import timedelta

from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.exc import OperationalError

from .. import features
from ..auth import passwords
from ..auth.cli import ORG_MEDASST, buat_developer
from ..config import settings
from .models import Entitlement, Unit, User, UserRole
from .session import TenantContext, set_local, tenant_session
from .siapkan import FASILITAS_CONTOH, ORG_CONTOH, isi_contoh

UMUM, GIGI = "Poli Umum", "Poli Gigi"
# (nama email, nama lengkap, role, poli; None = seluruh RS)
AKUN = (
    ("admin", "Admin RS (contoh)", "facility_admin", None),
    ("daftar", "Petugas Pendaftaran (contoh)", "registration", None),
    ("perawat", "Perawat Umum (contoh)", "nurse", UMUM),
    ("dokter", "dr. Umum (contoh)", "doctor", UMUM),
    ("dokter.gigi", "drg. Gigi (contoh)", "doctor", GIGI),
    ("rekammedis", "Petugas Rekam Medis (contoh)", "medical_records", None),
    ("manajer", "Manajer RS (contoh)", "manager", None),
    ("auditor", "Auditor (contoh)", "auditor", None),
)
DOMAIN = "simulasi.medasst.id"


def isi(owner: Engine, password: str) -> list[tuple[str, str]]:
    """Kembalikan daftar (email, role)."""
    isi_contoh(owner.url.render_as_string(hide_password=False))
    sandi = passwords.hash_password(password)
    with tenant_session(TenantContext(ORG_CONTOH), owner) as s:
        unit = {u.name: u for u in s.scalars(select(Unit).where(Unit.facility_id == FASILITAS_CONTOH))}
        for nama in (UMUM, GIGI):
            if nama not in unit:
                unit[nama] = Unit(organization_id=ORG_CONTOH, facility_id=FASILITAS_CONTOH, name=nama)
                s.add(unit[nama])
        s.flush()
        for kode, nama, role, poli in AKUN:
            email = f"{kode}@{DOMAIN}"
            user = s.scalar(select(User).where(User.email == email))
            if user:
                user.password_hash, user.status = sandi, "active"
                continue
            user = User(organization_id=ORG_CONTOH, email=email, full_name=nama, status="active", password_hash=sandi)
            s.add(user)
            s.flush()
            s.add(UserRole(organization_id=ORG_CONTOH, user_id=user.id, role=role,
                           facility_id=None if role == "auditor" else FASILITAS_CONTOH,
                           unit_id=poli and unit[poli].id))
        set_local(s, platform="on")
        hari = features.today("Asia/Jakarta")
        if not s.scalar(select(func.count()).select_from(Entitlement)
                        .where(Entitlement.organization_id == ORG_CONTOH)):
            for f in ("scribe.triage", "scribe.soap", "docs.letters"):
                s.add(Entitlement(organization_id=ORG_CONTOH, facility_id=FASILITAS_CONTOH, unit_id=unit[UMUM].id,
                                  feature=f, source="PILOT", starts_on=hari, ends_on=hari + timedelta(days=90),
                                  reason="Data simulasi", created_by=user.id))
    dev = f"developer@{DOMAIN}"
    with tenant_session(TenantContext(ORG_MEDASST), owner) as s:
        ada = s.scalar(select(User).where(User.email == dev))
        if ada:
            ada.password_hash = sandi
    if not ada:
        buat_developer(owner, dev, "Developer (contoh)", password)
    return [*((f"{a[0]}@{DOMAIN}", a[2]) for a in AKUN), (dev, "developer")]


def main() -> None:
    if not settings.database_owner_url:
        sys.exit("Database belum disiapkan. Jalankan siapkan-database.bat.")
    password = "-".join(secrets.token_hex(2) for _ in range(4))
    engine = create_engine(settings.database_owner_url)
    try:
        akun = isi(engine, password)
    except OperationalError:
        sys.exit("Tidak bisa terhubung ke database. Pastikan layanan PostgreSQL menyala.")
    print(f"Data contoh siap. Masuk di {settings.public_url}/masuk\n")
    for email, role in akun:
        print(f"  {email:<38} {role}")
    print(f"\nPassword semua akun di atas: {password}")
    print("Admin, auditor, dan developer akan diminta memasang aplikasi autentikator saat pertama masuk.")


if __name__ == "__main__":
    main()
