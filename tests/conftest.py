import os
from datetime import timedelta
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, update

from medasst import crypto, main
from medasst.auth import routes, service
from medasst.auth.cli import buat_admin
from medasst.config import settings
from medasst.db.models import AuthSession, Entitlement, Facility, Organization, Unit, User, UserRole
from medasst.db.session import TenantContext, set_local, tenant_session
from medasst.db.siapkan import siapkan
from medasst.features import today

KUNCI = crypto.new_key()


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    """Uji tidak boleh memakai .env pengembang, memanggil API asli, atau menulis ke rekam_medis/."""
    for key in ("anthropic_key", "deepgram_key", "openai_key", "database_url", "smtp_host"):
        monkeypatch.setattr(settings, key, "")
    monkeypatch.setattr(settings, "data_key", KUNCI)
    monkeypatch.setattr(settings, "stt_provider", "deepgram")
    monkeypatch.setattr(settings, "demo_mode", "false")
    monkeypatch.setattr(main, "RECORDS", tmp_path / "rekam_medis")


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", "true")


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture(scope="module")
def pg_env():
    """Database kosong untuk satu berkas uji. Butuh TEST_PG_PASSWORD, dan PGPORT bila bukan 5432."""
    host, port = os.getenv("PGHOST", "127.0.0.1"), int(os.getenv("PGPORT", "5432"))
    sandi = os.getenv("TEST_PG_PASSWORD", "")
    if not sandi and not os.getenv("CI"):   # di CI database wajib ada
        pytest.skip("TEST_PG_PASSWORD belum diisi")
    db = f"medasst_test_{uuid4().hex[:8]}"
    yield siapkan(host, port, sandi, db)
    with psycopg.connect(host=host, port=port, user="postgres", password=sandi, dbname="postgres",
                         autocommit=True) as c:
        c.execute(f"DROP DATABASE {db} WITH (FORCE)")


def _engine(url):
    e = create_engine(url)
    yield e
    e.dispose()


@pytest.fixture(scope="module")
def pg(pg_env):
    yield from _engine(pg_env["DATABASE_URL"])


@pytest.fixture(scope="module")
def pg_owner(pg_env):
    yield from _engine(pg_env["DATABASE_OWNER_URL"])


@pytest.fixture
def api(pg_env, monkeypatch):
    """Pembuat browser: tiap panggilan `api()` punya cookie sendiri."""
    monkeypatch.setattr(settings, "database_url", pg_env["DATABASE_URL"])
    return lambda ip="10.0.0.1": TestClient(main.app, base_url="https://testserver", client=(ip, 1234))


class Akun:
    PASSWORD = "kuda biru melompat pagar"

    def __init__(self, pg, pg_owner):
        self.email, self.ctx = f"{uuid4().hex}@contoh.id", TenantContext(uuid4())
        with tenant_session(self.ctx, pg_owner) as s:      # organisasi hanya boleh dibuat pemilik tabel
            s.add(Organization(id=self.ctx.organization_id, name="RS Contoh"))
        buat_admin(self.ctx.organization_id, self.email.upper(), "Dewi", self.PASSWORD, pg)
        with tenant_session(self.ctx, pg) as s:
            self.id = s.scalar(select(User.id))

    def tanpa_mfa(self, pg_owner):
        """Role yang tidak wajib MFA, untuk uji yang hanya menyangkut password."""
        with tenant_session(self.ctx, pg_owner) as s:
            f = Facility(organization_id=self.ctx.organization_id, name="RS")
            s.add(f)
            s.flush()
            s.execute(update(UserRole).values(role="registration", facility_id=f.id))


@pytest.fixture
def akun(pg, pg_owner):
    return Akun(pg, pg_owner)


class RS:
    """Satu organisasi dengan dua fasilitas. `rs.masuk("doctor")` memberi browser yang sudah login."""

    def __init__(self, pg, pg_owner, api):
        self.pg, self.owner, self.api = pg, pg_owner, api
        self.org, self.fac, self.fac2, self.unit, self.unit_b, self.unit2 = (uuid4() for _ in range(6))
        self.ctx = TenantContext(self.org, facility_ids=(self.fac, self.fac2))
        with tenant_session(self.ctx, pg_owner) as s:
            s.add(Organization(id=self.org, name="Org"))
            s.flush()
            s.add_all([Facility(id=self.fac, organization_id=self.org, name="RS Satu"),
                       Facility(id=self.fac2, organization_id=self.org, name="RS Dua")])
            s.flush()
            for uid, fac, nama in ((self.unit, self.fac, "Poli Umum"), (self.unit_b, self.fac, "Poli Gigi"),
                                   (self.unit2, self.fac2, "Poli Umum")):
                s.add(Unit(id=uid, organization_id=self.org, facility_id=fac, name=nama))

    def masuk(self, role=None, fac="fac", unit="unit", platform=False, nama=None):
        """`fac=None` untuk role tingkat organisasi, `unit=None` untuk seluruh fasilitas."""
        if role in ("organization_admin", "auditor"):
            fac = unit = None
        elif role in ("facility_admin", "manager"):
            unit = None
        uid, token = uuid4(), service.secrets.token_urlsafe(16)
        with tenant_session(self.ctx, self.owner) as s:
            s.add(User(id=uid, organization_id=self.org, email=f"{uid.hex}@contoh.id", full_name=nama or f"Tes {role}",
                       status="active", platform_admin=platform, mfa_enabled_at=func.now(),
                       password_hash=SANDI_HASH))
            s.flush()
            if role:
                s.add(UserRole(organization_id=self.org, user_id=uid, role=role, facility_id=fac and getattr(self, fac),
                               unit_id=unit and fac and getattr(self, unit)))
            s.add(AuthSession(organization_id=self.org, user_id=uid, token_hash=service._hash(token), mfa_at=func.now(),
                              expires_at=func.now() + service.SESSION_MAX, ip="", user_agent=""))
        c = self.api()
        c.cookies.set(routes.COOKIE, token)
        c.headers["X-CSRF-Token"] = service.csrf_token(token)
        c.base_url = "https://testserver/api/v1/"
        c.uid = uid
        return c

    def buka(self, fitur="scribe.soap", unit="unit", hari=60, mulai=0, quota=None):
        """Beri hak fitur langsung lewat pemilik tabel."""
        hari_ini = today("Asia/Jakarta")
        with tenant_session(self.ctx, self.owner) as s:
            set_local(s, platform="on")
            e = Entitlement(organization_id=self.org, facility_id=self.fac, unit_id=unit and getattr(self, unit),
                            feature=fitur, source="PILOT", quota=quota, starts_on=hari_ini + timedelta(mulai),
                            ends_on=hari_ini + timedelta(hari), reason="uji", created_by=uuid4())
            s.add(e)
            s.flush()
            return e.id

    def kunjungan(self, dokter, unit="unit", consent="granted", **pasien):
        """Pasien baru dengan kunjungan TERDAFTAR."""
        c = self.masuk("registration", unit=unit)
        x = c.post("patients", json={"full_name": "Budi Santoso", "birth_date": "1980-05-01", "sex": "male",
                                     "duplicate_confirmed": True, **pasien}).json()
        r = c.post("encounters", json={
            "patient_id": x["id"], "unit_id": str(getattr(self, unit)), "doctor_id": str(dokter.uid), "payer": "Umum",
            "consent": consent and {"status": consent, "given_by": "Budi", "relationship": "pasien",
                                    "text_version": "0"}})
        assert r.status_code == 201, r.text
        return r.json()

    def baca(self, stmt):
        with tenant_session(self.ctx, self.pg) as s:
            hasil = s.scalars(stmt).all()
            s.expunge_all()
            return hasil


SANDI_HASH = service.passwords.hash_password(Akun.PASSWORD)


@pytest.fixture
def rs(pg, pg_owner, api):
    return RS(pg, pg_owner, api)


def kode(r):
    return r.status_code, r.json()["error"]["code"]
