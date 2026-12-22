import os
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select

from medasst import main
from medasst.auth.cli import buat_admin
from medasst.config import settings
from medasst.db.models import Organization, User
from medasst.db.session import TenantContext, tenant_session
from medasst.db.siapkan import siapkan


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    """Uji tidak boleh memakai .env pengembang, memanggil API asli, atau menulis ke rekam_medis/."""
    for key in ("anthropic_key", "deepgram_key", "openai_key", "database_url", "smtp_host"):
        monkeypatch.setattr(settings, key, "")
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


@pytest.fixture
def akun(pg, pg_owner):
    return Akun(pg, pg_owner)
