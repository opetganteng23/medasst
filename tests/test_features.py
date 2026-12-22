"""Hak fitur per poli, masa berlaku, dan pencatatan pemakaian."""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import RS, kode
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from medasst import features
from medasst.api.errors import ApiError
from medasst.auth.cli import buat_developer
from medasst.db import simulasi
from medasst.db.models import AuditLog, Entitlement, Unit, UsageEvent
from medasst.db.session import TenantContext, set_local, tenant_session

HARI = features.today("Asia/Jakarta")


def isi(**x):
    return {"feature": "scribe.soap", "starts_on": str(HARI), "ends_on": str(HARI + timedelta(60)),
            "reason": "pilot poli umum", **x}


def fitur(c, **q):
    return [f for f in c.get("me/features", params=q).json()["features"] if not f.startswith("core.")]


def test_fitur_dibuka_untuk_satu_poli(rs):
    dev, dokter, gigi = rs.masuk(platform=True), rs.masuk("doctor"), rs.masuk("doctor", unit="unit_b")
    assert fitur(dokter) == []
    assert len(dokter.get("me/features").json()["features"]) == 4      # yang wajib selalu ada
    r = dev.post("admin/entitlements", json=isi(unit_id=str(rs.unit), contract_no="K-1"))
    assert r.status_code == 201
    e = r.json()
    assert (e["state"], e["days_left"], e["facility"]["name"], e["unit"]["name"], e["organization"]["name"]) == (
        "active", 60, "RS Satu", "Poli Umum", "Org")
    assert fitur(dokter) == ["scribe.soap"] and fitur(gigi) == []
    [log] = rs.baca(select(AuditLog).where(AuditLog.action == "entitlement.grant"))
    assert log.actor_role == "platform_admin" and log.detail["reason"] == "pilot poli umum"
    p = dev.patch(f"admin/entitlements/{e['id']}", json={"revoked": True, "reason": "pilot selesai"}).json()
    assert p["state"] == "revoked" and fitur(dokter) == []
    assert kode(dev.patch(f"admin/entitlements/{e['id']}", json={"revoked": True, "reason": "ulang lagi"})) == (
        409, "ALREADY_REVOKED")


def test_hanya_admin_aplikasi_yang_membuka_fitur(rs):
    for role in ("organization_admin", "facility_admin", "doctor"):
        c = rs.masuk(role)
        assert c.post("admin/entitlements", json=isi(unit_id=str(rs.unit))).status_code == 403
        assert c.get("admin/catalog").status_code == 403
    # Walaupun kode aplikasinya keliru, database tetap menolak.
    with pytest.raises(DBAPIError, match="row-level security"), tenant_session(rs.ctx, rs.pg) as s:
        s.add(Entitlement(organization_id=rs.org, feature="scribe.soap", source="PLAN", starts_on=HARI, ends_on=HARI,
                          reason="x", created_by=uuid4()))


def test_admin_aplikasi_tidak_melihat_data_pasien(rs):
    dev = rs.masuk(platform=True)
    rs.masuk("registration").post("patients", json={"full_name": "Budi", "birth_date": "1980-01-01", "sex": "male"})
    assert dev.get("patients", params={"q": "budi"}).status_code == 403
    with tenant_session(TenantContext(uuid4()), rs.pg) as s:
        set_local(s, platform="on")
        assert s.scalar(select(func.count()).select_from(Unit)) >= 3
        for tabel in ("patients", "allergies", "counters", "users", "idempotency_keys"):
            assert s.scalar(text(f"SELECT count(*) FROM {tabel}")) == 0


def test_fitur_wajib_dan_belum_jadi_tidak_bisa_diatur(rs):
    dev, admin = rs.masuk(platform=True), rs.masuk("facility_admin")
    for f in features.ALWAYS_ON:
        assert kode(dev.post("admin/entitlements", json=isi(feature=f, unit_id=str(rs.unit)))) == (
            409, "FEATURE_ALWAYS_ON")
        assert kode(admin.patch(f"units/{rs.unit}/features", json={"feature": f, "enabled": False})) == (
            409, "FEATURE_ALWAYS_ON")
    assert kode(dev.post("admin/entitlements", json=isi(feature="scribe.live", unit_id=str(rs.unit)))) == (
        409, "FEATURE_NOT_RELEASED")


def test_admin_rs_mengatur_fitur_dalam_paketnya(rs):
    rs.buka(unit=None)
    admin, dokter = rs.masuk("facility_admin"), rs.masuk("doctor")
    paket = admin.get(f"facilities/{rs.fac}/features").json()
    assert [f["feature"] for f in paket["features"]] == ["scribe.soap"]       # fitur lain tidak disebut
    assert {u["unit"]["name"]: u["enabled"] for u in paket["features"][0]["units"]} == {
        "Poli Gigi": True, "Poli Umum": True}
    paket = admin.patch(f"units/{rs.unit}/features", json={"feature": "scribe.soap", "enabled": False}).json()
    assert {u["unit"]["name"]: u["enabled"] for u in paket["features"][0]["units"]} == {
        "Poli Gigi": True, "Poli Umum": False}
    assert fitur(dokter, unit_id=str(rs.unit)) == [] and fitur(dokter, unit_id=str(rs.unit_b)) == ["scribe.soap"]
    assert kode(admin.patch(f"units/{rs.unit}/features", json={"feature": "docs.letters", "enabled": True})) == (
        403, "FEATURE_NOT_ENTITLED")
    assert admin.get(f"facilities/{rs.fac2}/features").status_code == 403


@pytest.mark.parametrize("mulai, hari, status, boleh", [
    (0, 60, "active", True), (0, 5, "expiring", True), (-30, -1, "grace", True), (-60, -15, "expired", False),
    (3, 60, "scheduled", False)])
def test_masa_berlaku(rs, mulai, hari, status, boleh):
    rs.buka(mulai=mulai, hari=hari)
    dev, admin = rs.masuk(platform=True), rs.masuk("facility_admin")
    [e] = dev.get("admin/entitlements", params={"facility_id": str(rs.fac)}).json()["items"]
    assert e["state"] == status
    assert (fitur(rs.masuk("doctor")) == ["scribe.soap"]) is boleh
    peringatan = admin.get("me/features").json()["warnings"]
    assert bool(peringatan) is (status in ("expiring", "grace"))


def test_hak_berlaku_tepat_sampai_rs_itu(rs, pg, pg_owner, api):
    rs.buka(unit=None)
    lain = RS(pg, pg_owner, api)
    assert fitur(lain.masuk("doctor")) == [] == fitur(rs.masuk("doctor", fac="fac2", unit="unit2"))


def test_kuota_dan_pencatatan(rs):
    rs.buka(quota=2)
    satu = uuid4()

    def catat(sumber):
        with tenant_session(rs.ctx, rs.pg) as s:
            u = s.get(Unit, rs.unit)
            features.require(s, u, "scribe.soap")
            features.record(s, u, "scribe.soap", "recording", sumber)
    for sumber in (satu, satu, satu):       # percobaan ulang tidak menambah hitungan
        catat(sumber)
    assert len(rs.baca(select(UsageEvent))) == 1
    catat(uuid4())
    with pytest.raises(ApiError) as e:
        catat(uuid4())
    assert e.value.code == "QUOTA_EXCEEDED" and e.value.fields == {"manual": True}
    assert rs.masuk("facility_admin").get(f"facilities/{rs.fac}/features").json()["quota"] == {"used": 2, "limit": 2}
    with pytest.raises(ValueError), tenant_session(rs.ctx, rs.pg) as s:
        features.record(s, s.get(Unit, rs.unit), "scribe.soap", "ngawur", satu)


def test_buat_developer(pg_owner, api):
    email = f"{uuid4().hex}@contoh.id"
    buat_developer(pg_owner, email, "Opet", "kuda biru melompat pagar")
    me = api().post("/api/v1/auth/login", json={"email": email, "password": "kuda biru melompat pagar"}).json()
    assert me["platform_admin"] and me["mfa"] == "enroll" and me["memberships"] == []


def test_data_simulasi(pg_owner, api):
    for sandi in ("ab12-cd34-ef56-7890", "zz12-cd34-ef56-7890"):      # dijalankan ulang mengganti password
        akun = simulasi.isi(pg_owner, sandi)
        for email, role in akun:
            me = api().post("/api/v1/auth/login", json={"email": email, "password": sandi}).json()
            assert me["platform_admin"] if role == "developer" else me["memberships"][0]["role"] == role
    with tenant_session(TenantContext(simulasi.ORG_CONTOH), pg_owner) as s:     # riwayat dashboard hanya diisi sekali
        e = s.scalars(select(UsageEvent)).all()
        assert len({x.created_at.date() for x in e}) > 40 and max(x.created_at for x in e) < datetime.now(UTC)
        assert all(x.stage == "failed" or x.stage in dict(features.CATALOG[x.feature].stages) for x in e)
