"""Isolasi tenant, migrasi, dan cadangan. Butuh PostgreSQL sungguhan: isi TEST_PG_PASSWORD (dan PGPORT bila perlu)."""
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError, IntegrityError

from medasst.db import TenantContext, cadangan, tenant_session
from medasst.db.migrate import migrate
from medasst.db.models import AuthSession, Base, Facility, Organization, PasswordToken, Unit, User, UserRole
from medasst.db.siapkan import isi_contoh, siapkan, tulis_env

HOST, PORT = os.getenv("PGHOST", "127.0.0.1"), int(os.getenv("PGPORT", "5432"))
SANDI = os.getenv("TEST_PG_PASSWORD", "")
DB = "medasst_test"

# Di CI database wajib ada, supaya uji isolasi tidak pernah terlewat diam-diam.
pytestmark = pytest.mark.skipif(not SANDI and not os.getenv("CI"), reason="TEST_PG_PASSWORD belum diisi")


def admin(dbname="postgres"):
    return psycopg.connect(host=HOST, port=PORT, user="postgres", password=SANDI, dbname=dbname, autocommit=True)


@pytest.fixture(scope="module")
def env():
    with admin() as c:
        c.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
    yield siapkan(HOST, PORT, SANDI, DB)
    with admin() as c:
        c.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")


@pytest.fixture(scope="module")
def engine(env):
    e = create_engine(env["DATABASE_URL"], pool_size=1, max_overflow=0)  # satu koneksi, supaya konteks bocor ketahuan
    yield e
    e.dispose()


class Tenant:
    """Satu organisasi dengan dua fasilitas, dibuat oleh pemilik tabel."""
    def __init__(self, owner):
        self.org, self.fac, self.fac2, self.unit, self.unit2, self.user = (uuid4() for _ in range(6))
        self.ctx = TenantContext(self.org)
        with tenant_session(self.ctx, owner) as s:
            s.add(Organization(id=self.org, name="Org"))
            s.flush()
            s.add_all([Facility(id=self.fac, organization_id=self.org, name="RS 1"),
                       Facility(id=self.fac2, organization_id=self.org, name="RS 2"),
                       User(id=self.user, organization_id=self.org, email=f"{self.user}@contoh.id", full_name="U")])
            s.flush()
            s.add_all([Unit(id=self.unit, organization_id=self.org, facility_id=self.fac, name="Poli Umum"),
                       Unit(id=self.unit2, organization_id=self.org, facility_id=self.fac2, name="Poli Umum")])
            s.flush()
            nanti = datetime.now(UTC) + timedelta(hours=1)
            s.add_all([UserRole(organization_id=self.org, user_id=self.user, role="organization_admin"),
                       AuthSession(organization_id=self.org, user_id=self.user, token_hash=str(uuid4()),
                                   expires_at=nanti, ip="", user_agent=""),
                       PasswordToken(organization_id=self.org, user_id=self.user, token_hash=str(uuid4()),
                                     expires_at=nanti, purpose="reset")])


@pytest.fixture(scope="module")
def ab(env):
    owner = create_engine(env["DATABASE_OWNER_URL"])
    yield Tenant(owner), Tenant(owner)
    owner.dispose()


SEMUA = [Organization, Facility, Unit, User, UserRole, AuthSession, PasswordToken]


@pytest.mark.parametrize("model", SEMUA)
def test_tanpa_konteks_tidak_ada_data(engine, ab, model):
    with tenant_session(ab[0].ctx, engine) as s:
        assert s.scalars(select(model)).all()
    with engine.begin() as c:       # koneksi yang sama, transaksi berikutnya
        assert c.execute(select(model)).all() == []


@pytest.mark.parametrize("model", SEMUA)
def test_organisasi_lain_tidak_terlihat(engine, ab, model):
    a, b = ab
    kolom = model.id if model is Organization else model.organization_id
    with tenant_session(a.ctx, engine) as s:
        assert set(s.scalars(select(kolom))) == {a.org}
        assert s.scalars(select(model).where(kolom == b.org)).all() == []


def test_tidak_bisa_menulis_ke_organisasi_lain(engine, ab):
    a, b = ab
    with pytest.raises(DBAPIError, match="row-level security"), tenant_session(a.ctx, engine) as s:
        s.add(Facility(organization_id=b.org, name="Susupan"))
    with tenant_session(a.ctx, engine) as s:
        ubah = s.execute(text("UPDATE facilities SET name = 'x' WHERE organization_id = :o"), {"o": b.org})
        assert ubah.rowcount == 0
    with pytest.raises(DBAPIError, match="row-level security"), tenant_session(a.ctx, engine) as s:
        s.execute(text("UPDATE units SET organization_id = :o WHERE id = :u"), {"o": b.org, "u": a.unit})


def test_foreign_key_tidak_bisa_menunjuk_organisasi_lain(engine, ab):
    a, b = ab
    with pytest.raises(IntegrityError), tenant_session(a.ctx, engine) as s:
        s.add(Unit(organization_id=a.org, facility_id=b.fac, name="Susupan"))


def test_konteks_fasilitas_membatasi_fasilitas_lain(engine, ab):
    a, _ = ab
    ctx = TenantContext(a.org, a.fac)
    with tenant_session(ctx, engine) as s:
        assert s.scalars(select(Facility.id)).all() == [a.fac]
        assert s.scalars(select(Unit.id)).all() == [a.unit]
    with pytest.raises(DBAPIError, match="row-level security"), tenant_session(ctx, engine) as s:
        s.add(Unit(organization_id=a.org, facility_id=a.fac2, name="Susupan"))


def test_admin_fasilitas_tidak_bisa_memberi_atau_mencabut_role_organisasi(engine, ab):
    a, _ = ab
    ctx = TenantContext(a.org, a.fac)
    with pytest.raises(DBAPIError, match="row-level security"), tenant_session(ctx, engine) as s:
        s.add(UserRole(organization_id=a.org, user_id=a.user, role="auditor"))
    with tenant_session(ctx, engine) as s:
        assert s.execute(text("DELETE FROM user_roles")).rowcount == 0
        s.add(UserRole(organization_id=a.org, user_id=a.user, role="doctor", facility_id=a.fac, unit_id=a.unit))


def test_aplikasi_tidak_bisa_mematikan_rls(engine, ab):
    for perintah in ("ALTER TABLE users DISABLE ROW LEVEL SECURITY", "DROP POLICY baca ON users",
                     "SET ROLE medasst_owner", "DELETE FROM organizations", "CREATE TABLE x (id int)"):
        with pytest.raises(DBAPIError), engine.begin() as c:
            c.execute(text(perintah))
    with engine.connect() as c:
        kebal = c.execute(text("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user")).scalar()
        assert kebal is False


def test_semua_tabel_memakai_rls(env):
    with admin(DB) as c:
        tanpa = c.execute(
            "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r' "
            "AND relname <> 'alembic_version' AND NOT (relrowsecurity AND relforcerowsecurity)").fetchall()
    assert tanpa == []


def test_migrasi_cocok_dengan_model_dan_bisa_turun_naik(env):
    url = env["DATABASE_OWNER_URL"].replace(DB, f"{DB}_migrasi")
    with admin() as c:
        c.execute(f"DROP DATABASE IF EXISTS {DB}_migrasi WITH (FORCE)")
        c.execute(f"CREATE DATABASE {DB}_migrasi OWNER medasst_owner")
    try:
        for _ in range(2):
            migrate(url)
            migrate(url, "base", down=True)
        migrate(url)
        e = create_engine(url)
        with e.connect() as c:
            assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []
        e.dispose()
    finally:
        with admin() as c:
            c.execute(f"DROP DATABASE IF EXISTS {DB}_migrasi WITH (FORCE)")


def test_cadangan_bisa_dipulihkan_lengkap_dengan_rls(env, ab, tmp_path):
    isi_contoh(env["DATABASE_OWNER_URL"])
    isi_contoh(env["DATABASE_OWNER_URL"])   # dijalankan ulang tidak menggandakan
    berkas = cadangan.buat(env["DATABASE_BACKUP_URL"], tmp_path)
    url = URL.create("postgresql", "postgres", SANDI, HOST, PORT)
    nama = cadangan.pulihkan(berkas, url)
    try:
        jumlah = cadangan.isi_database(url, nama)
        assert jumlah == cadangan.isi_database(url, DB)
        assert jumlah["organizations"] == 3
        e = create_engine(env["DATABASE_URL"].replace(DB, nama))
        with tenant_session(ab[0].ctx, e) as s:
            assert s.scalars(select(Organization.id)).all() == [ab[0].org]
        with e.begin() as c:
            assert c.execute(select(User.id)).all() == []
        e.dispose()
    finally:
        with admin() as c:
            c.execute(f"DROP DATABASE IF EXISTS {nama} WITH (FORCE)")


def test_cadangan_rusak_tidak_meninggalkan_database(env, tmp_path):
    def hasil_pulih():
        with admin() as c:
            return c.execute("SELECT datname FROM pg_database WHERE datname LIKE 'medasst_pulih_%'").fetchall()

    sebelum = hasil_pulih()
    rusak = tmp_path / "rusak.dump"
    rusak.write_bytes(b"bukan cadangan")
    with pytest.raises(RuntimeError):
        cadangan.pulihkan(rusak, URL.create("postgresql", "postgres", SANDI, HOST, PORT))
    assert hasil_pulih() == sebelum


def test_menyiapkan_ulang_tidak_menghapus_data(env, ab):
    baru = siapkan(HOST, PORT, SANDI, DB)
    env.update(baru)
    e = create_engine(baru["DATABASE_URL"])
    with tenant_session(ab[0].ctx, e) as s:
        assert s.get(Organization, UUID(str(ab[0].org)))
    e.dispose()


def test_tulis_env_mengganti_tanpa_merusak_baris_lain(tmp_path):
    p = tmp_path / ".env"
    p.write_text("DEEPGRAM_API_KEY=abc\nDATABASE_URL=\n")
    tulis_env({"DATABASE_URL": r"postgresql://a:b\1@h/d", "DATABASE_OWNER_URL": "x"}, p)
    assert p.read_text() == "DEEPGRAM_API_KEY=abc\nDATABASE_URL=postgresql://a:b\\1@h/d\nDATABASE_OWNER_URL=x\n"
