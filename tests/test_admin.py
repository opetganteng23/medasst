"""MFA, izin, log audit, pengguna, dan pengaturan fasilitas."""
import re
import time
from uuid import uuid4

import pytest
from conftest import Akun, kode
from cryptography.exceptions import InvalidTag
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from medasst import crypto, main
from medasst.auth import mfa
from medasst.auth.permissions import PERMISSIONS
from medasst.db.models import ROLES, AuditLog, IdempotencyKey, User
from medasst.db.session import tenant_session


# ---------- MFA ----------
def test_kode_totp_sesuai_rfc_6238():
    rahasia = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    for waktu, kode_benar in ((59, "287082"), (1111111109, "081804"), (20000000000, "353130")):
        assert mfa.code(rahasia, waktu // 30) == kode_benar


def test_admin_wajib_mfa(api, akun):
    c = api()
    r = c.post("/api/v1/auth/login", json={"email": akun.email, "password": akun.PASSWORD})
    assert r.json()["mfa"] == "enroll"
    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    assert kode(c.get("/api/v1/users")) == (403, "MFA_REQUIRED")
    d = c.post("/api/v1/auth/mfa/enroll").json()
    assert d["secret"] in d["otpauth_uri"] and d["qr_svg"].startswith("<svg")
    assert c.get("/api/v1/users").status_code == 403      # mendaftar saja belum cukup
    langkah = int(time.time() // mfa.STEP)
    benar = mfa.code(d["secret"], langkah)
    assert kode(c.post("/api/v1/auth/mfa/verify", json={"code": "000000" if benar != "000000" else "111111"})) == (
        403, "WRONG_CODE")
    r = c.post("/api/v1/auth/mfa/verify", json={"code": benar}).json()
    assert r["mfa"] == "ok" and len(r["recovery_codes"]) == 8
    assert c.get("/api/v1/users").status_code == 200

    b = api()
    r2 = b.post("/api/v1/auth/login", json={"email": akun.email, "password": akun.PASSWORD}).json()
    b.headers["X-CSRF-Token"] = r2["csrf_token"]
    assert r2["mfa"] == "verify" and kode(b.get("/api/v1/users")) == (403, "MFA_REQUIRED")
    assert kode(b.post("/api/v1/auth/mfa/enroll")) == (409, "MFA_ALREADY_ENABLED")
    assert kode(b.post("/api/v1/auth/mfa/verify", json={"code": benar})) == (403, "WRONG_CODE")   # sudah dipakai
    cadangan = {"code": r["recovery_codes"][0].upper()}
    assert b.post("/api/v1/auth/mfa/verify", json=cadangan).json()["mfa"] == "ok"
    assert kode(b.post("/api/v1/auth/mfa/verify", json=cadangan)) == (403, "WRONG_CODE")


def test_enkripsi_terikat_organisasi_dan_kolom():
    a, b = uuid4(), uuid4()
    rahasia = crypto.encrypt("3171234567890001", a, "nik")
    assert "3171" not in rahasia and crypto.decrypt(rahasia, a, "nik") == "3171234567890001"
    for org, kolom in ((b, "nik"), (a, "phone")):
        with pytest.raises(InvalidTag):
            crypto.decrypt(rahasia, org, kolom)
    assert crypto.blind_index("1", a, "nik") != crypto.blind_index("1", b, "nik")


# ---------- izin ----------
# Boleh dipakai semua yang sudah login. Endpoint lain wajib menyebut izinnya.
TANPA_IZIN_KHUSUS = {"/me/features", "/facilities", "/facilities/{facility_id}", "/units", "/schedules",
                     "/facilities/{facility_id}/note-templates", "/facilities/{facility_id}/vocab-terms",
                     "/terminology/icd10"}


def _izin(dependant):
    for d in dependant.dependencies:
        if hasattr(d.call, "permission"):
            yield d.call.permission
        elif d.call.__name__ == "platform_only":
            yield "platform"
        yield from _izin(d)


def endpoint():
    rute = []
    for r in main.app.routes:       # FastAPI baru menyimpan router bertingkat, versi lama meratakannya
        rute += r.effective_route_contexts() if hasattr(r, "effective_route_contexts") else [r]
    for r in rute:
        if getattr(r, "path", "").startswith("/api/v1/") and "/auth/" not in r.path and r.path != "/api/v1/health":
            yield r


def test_setiap_endpoint_menyebut_izinnya():
    assert list(endpoint())
    for r in endpoint():
        jalur = r.path.removeprefix("/api/v1")
        izin = list(_izin(r.dependant))
        if jalur in TANPA_IZIN_KHUSUS and r.methods == {"GET"}:
            assert "signed_in" in {d.call.__name__ for d in r.dependant.dependencies}, jalur
        else:
            assert izin, f"{r.methods} {jalur} belum menyebut izin"


def _alamat(r):
    return re.sub(r"\{\w+\}", str(uuid4()), r.path)


def test_setiap_role_ditolak_di_endpoint_yang_bukan_haknya(rs):
    browser = {role: rs.masuk(role) for role in ROLES}
    for r in endpoint():
        for izin in _izin(r.dependant):
            for role, c in browser.items():
                if izin == "platform" or role not in PERMISSIONS[izin]:
                    for m in r.methods:
                        j = c.request(m, "https://testserver" + _alamat(r), json={})
                        assert j.status_code in (403, 422), (role, m, r.path, j.status_code)


def test_admin_tidak_punya_izin_klinis():
    klinis = {k for k in PERMISSIONS if k.split(".")[0] in (
        "patient", "allergy", "encounter", "consent", "triage", "recording", "transcript", "note", "document",
        "record")}
    for izin in klinis:
        assert not PERMISSIONS[izin] & {"organization_admin", "facility_admin", "manager", "auditor"}, izin


def test_tanpa_login(api):
    c = api()
    for r in endpoint():
        for m in r.methods:
            assert c.request(m, _alamat(r), json={}).status_code == 401, r.path


# ---------- log audit ----------
def test_log_audit_tidak_bisa_diubah(rs):
    c = rs.masuk("facility_admin")
    c.patch(f"facilities/{rs.fac}", json={"phone": "021"})
    for perintah in ("UPDATE audit_logs SET action = 'x'", "DELETE FROM audit_logs"):
        with pytest.raises(DBAPIError, match="permission denied"), tenant_session(rs.ctx, rs.pg) as s:
            s.execute(text(perintah))


def test_akses_ditolak_dan_percobaan_antar_rs_tercatat(rs, pg, pg_owner, api):
    from conftest import RS
    lain, dokter, admin = RS(pg, pg_owner, api), rs.masuk("doctor"), rs.masuk("facility_admin")
    assert kode(dokter.get("users")) == (403, "FORBIDDEN")
    r = admin.get(f"facilities/{lain.fac}")
    assert kode(r) == (404, "NOT_FOUND")
    log = {x.actor_id: x for x in rs.baca(select(AuditLog).where(AuditLog.result == "denied"))}
    assert log[dokter.uid].detail["path"] == "/api/v1/users"
    assert log[admin.uid].target_id == lain.fac
    assert str(log[admin.uid].correlation_id) == r.json()["error"]["correlation_id"] == r.headers["x-correlation-id"]
    assert not lain.baca(select(AuditLog))


def test_login_gagal_dan_berhasil_tercatat(api, akun, pg):
    for sandi in ("salah", akun.PASSWORD):
        api().post("/api/v1/auth/login", json={"email": akun.email, "password": sandi})
    with tenant_session(akun.ctx, pg) as s:
        assert s.scalars(select(AuditLog.result).order_by(AuditLog.created_at)).all() == ["failed", "ok"]


def test_membaca_dan_mengekspor_log(rs):
    satu, dua = rs.masuk("facility_admin"), rs.masuk("facility_admin", fac="fac2", nama="=HYPERLINK(1)")
    for _ in range(3):
        satu.patch(f"facilities/{rs.fac}", json={"phone": "021"})
    dua.patch(f"facilities/{rs.fac2}", json={"phone": "022"})
    a = satu.get("audit-logs", params={"limit": 2}).json()
    b = satu.get("audit-logs", params={"limit": 2, "cursor": a["next_cursor"]}).json()
    assert len(a["items"]) == 2 and len(b["items"]) == 1 and b["next_cursor"] is None
    assert {x["actor_id"] for x in a["items"] + b["items"]} == {str(satu.uid)}      # bukan milik RS Dua
    org = rs.masuk("organization_admin")
    assert len(org.get("audit-logs", params={"action": "facility."}).json()["items"]) == 4
    assert kode(satu.get("audit-logs", params={"cursor": "ngawur"})) == (400, "INVALID_CURSOR")
    csv = org.get("audit-logs/export")
    assert "'=HYPERLINK(1)" in csv.text and "attachment" in csv.headers["content-disposition"]


# ---------- pengguna ----------
def baru(**isi):
    return {"full_name": "Budi", "email": f"{uuid4().hex}@contoh.id", "role": "doctor", **isi}


def test_mengundang_pengguna(rs, api):
    admin = rs.masuk("facility_admin")
    r = admin.post("users", json=baru(unit_id=str(rs.unit)))
    assert r.status_code == 201
    u = r.json()
    assert u["status"] == "invited"
    assert (u["roles"][0]["role"], u["roles"][0]["unit"]["name"]) == ("doctor", "Poli Umum")
    token = u["invite_link"].split("token=")[1]
    c = api()
    assert c.post("/api/v1/auth/password/reset", json={"token": token, "password": Akun.PASSWORD}).status_code == 204
    me = c.post("/api/v1/auth/login", json={"email": u["email"], "password": Akun.PASSWORD}).json()
    assert me["mfa"] == "ok" and me["memberships"][0]["facility"]["name"] == "RS Satu"
    assert kode(admin.post("users", json=baru(email=u["email"].upper(), unit_id=str(rs.unit)))) == (409, "EMAIL_TAKEN")
    assert kode(admin.post(f"users/{u['id']}/invite")) == (409, "ALREADY_ACTIVE")


def test_menonaktifkan_pengguna(rs):
    admin, dokter = rs.masuk("facility_admin"), rs.masuk("doctor")
    assert dokter.get("units").status_code == 200
    assert admin.patch(f"users/{dokter.uid}", json={"status": "disabled"}).json()["status"] == "disabled"
    assert dokter.get("units").status_code == 401
    log = rs.baca(select(AuditLog).where(AuditLog.action == "user.update"))
    assert log[0].target_id == dokter.uid and log[0].detail == {"status": "disabled"}


def test_admin_rs_tidak_bisa_menaikkan_hak(rs):
    admin, atasan, dokter2 = (rs.masuk("facility_admin"), rs.masuk("organization_admin"),
                              rs.masuk("doctor", fac="fac2", unit="unit2"))
    assert kode(admin.post(f"users/{admin.uid}/roles", json={"role": "doctor", "unit_id": str(rs.unit)})) == (
        409, "CANNOT_CHANGE_SELF")
    assert admin.patch(f"users/{atasan.uid}", json={"status": "disabled"}).status_code == 403
    assert admin.post(f"users/{atasan.uid}/mfa/reset").status_code == 403
    assert admin.patch(f"users/{dokter2.uid}", json={"status": "disabled"}).status_code == 403
    assert admin.post("users", json=baru(role="organization_admin")).status_code == 403
    assert admin.post("users", json=baru(facility_id=str(rs.fac2))).status_code == 403
    assert admin.post("users", json=baru(unit_id=str(rs.unit2))).status_code == 403
    assert {u["id"] for u in admin.get("users").json()["items"]} == {str(admin.uid)}
    assert atasan.post("users", json=baru(role="organization_admin", unit_id=None)).status_code == 201


def test_aplikasi_tidak_bisa_membuat_admin_aplikasi(rs):
    c = rs.masuk("doctor")
    for perintah in (f"UPDATE users SET platform_admin = true WHERE id = '{c.uid}'",
                     "INSERT INTO users (organization_id, email, full_name, platform_admin) "
                     f"VALUES ('{rs.org}', 'x@y.id', 'x', true)"):
        with pytest.raises(DBAPIError, match="permission denied"), tenant_session(rs.ctx, rs.pg) as s:
            s.execute(text(perintah))


def test_menghapus_role_dan_reset_mfa(rs):
    admin, dokter = rs.masuk("facility_admin"), rs.masuk("doctor")
    u = admin.post(f"users/{dokter.uid}/roles", json={"role": "nurse", "unit_id": str(rs.unit)}).json()
    assert kode(admin.post(f"users/{dokter.uid}/roles", json={"role": "nurse", "unit_id": str(rs.unit)})) == (
        409, "ROLE_EXISTS")
    perawat = next(r["id"] for r in u["roles"] if r["role"] == "nurse")
    u = admin.delete(f"users/{dokter.uid}/roles/{perawat}").json()
    assert [r["role"] for r in u["roles"]] == ["doctor"]
    assert admin.post(f"users/{dokter.uid}/mfa/reset").status_code == 204
    assert dokter.get("units").status_code == 401
    assert not rs.baca(select(User).where(User.id == dokter.uid))[0].mfa_enabled_at


def test_idempotensi(rs):
    admin, isi = rs.masuk("facility_admin"), baru(unit_id=str(rs.unit))
    kunci = {"Idempotency-Key": "abc"}
    a, b = (admin.post("users", json=isi, headers=kunci) for _ in range(2))
    assert a.json() == b.json() and a.status_code == b.status_code == 201
    assert kode(admin.post("users", json=baru(unit_id=str(rs.unit)), headers=kunci)) == (409, "IDEMPOTENCY_CONFLICT")
    assert isi["email"] not in rs.baca(select(IdempotencyKey.response))[0]


# ---------- fasilitas ----------
def test_pengaturan_fasilitas_dan_versi_persetujuan(rs):
    admin, petugas = rs.masuk("facility_admin"), rs.masuk("registration")
    awal = petugas.get(f"facilities/{rs.fac}").json()
    assert awal["consent_version"] == "0" and "menolak" in awal["consent_text"]
    teks = "Rekaman ini dipakai untuk membantu menulis catatan."
    for _ in range(2):      # menyimpan teks yang sama tidak membuat versi baru
        b = admin.patch(f"facilities/{rs.fac}", json={"consent_text": teks, "audio_days": 3}).json()
        assert (b["consent_version"], b["consent_text"], b["audio_days"]) == ("1", teks, 3)
    assert kode(admin.patch(f"facilities/{rs.fac}", json={"audio_days": 31})) == (422, "VALIDATION_ERROR")
    assert kode(admin.patch(f"facilities/{rs.fac}", json={"timezone": "Asia/Ngawur"})) == (422, "VALIDATION_ERROR")
    assert admin.patch(f"facilities/{rs.fac2}", json={"phone": "1"}).status_code == 403
    assert petugas.patch(f"facilities/{rs.fac}", json={"phone": "1"}).status_code == 403


def test_poli_dan_jadwal(rs):
    admin, dokter = rs.masuk("facility_admin"), rs.masuk("doctor", nama="dr. Ani")
    u = admin.post("units", json={"facility_id": str(rs.fac), "name": "Poli Anak"}).json()
    assert u["doctors"] == [] and u["status"] == "active"
    assert kode(admin.post("units", json={"facility_id": str(rs.fac), "name": "Poli Anak"})) == (409, "ALREADY_EXISTS")
    jadwal = {"unit_id": str(rs.unit), "doctor_id": str(dokter.uid), "weekday": 1, "starts": "08:00", "ends": "12:00"}
    j = admin.post("schedules", json=jadwal).json()
    assert kode(admin.post("schedules", json={**jadwal, "starts": "11:00", "ends": "13:00"})) == (
        409, "SCHEDULE_OVERLAP")
    assert kode(admin.post("schedules", json={**jadwal, "ends": "07:00"})) == (422, "VALIDATION_ERROR")
    assert kode(admin.post("schedules", json={**jadwal, "doctor_id": str(admin.uid)})) == (422, "NOT_A_DOCTOR")
    poli = {x["name"]: x for x in dokter.get("units").json()["items"]}
    assert set(poli) == {"Poli Anak", "Poli Gigi", "Poli Umum"}
    assert poli["Poli Umum"]["doctors"] == [
        {"id": str(dokter.uid), "full_name": "dr. Ani", "schedule": "Sen 08:00-12:00"}]
    assert admin.delete(f"schedules/{j['id']}").status_code == 204
    assert admin.get("schedules", params={"unit_id": str(rs.unit)}).json()["items"] == []


def test_templat_dan_kosakata(rs):
    admin, dokter = rs.masuk("facility_admin"), rs.masuk("doctor")
    for jalur, isi in (("note-templates", {"name": "ISPA", "body": "Batuk"}), ("vocab-terms", {"term": "Salbutamol"})):
        x = admin.post(f"facilities/{rs.fac}/{jalur}", json=isi).json()
        assert dokter.get(f"facilities/{rs.fac}/{jalur}").json()["items"] == [x]
        assert dokter.get(f"facilities/{rs.fac2}/{jalur}").status_code == 404
        assert admin.delete(f"{jalur}/{x['id']}").status_code == 204


def test_log_akses_tidak_memuat_pencarian():
    import logging
    r = logging.LogRecord("uvicorn.access", 20, "", 0, '%s - "%s %s HTTP/%s" %d',
                          ("1.1.1.1", "GET", "/api/v1/patients?q=Budi", "1.1", 200), None)
    logging.getLogger("uvicorn.access").filters[0].filter(r)
    assert "Budi" not in r.getMessage()


def test_health_tanpa_database(client):
    assert client.get("/api/v1/health").json() == {"status": "ok", "database": False}


def test_health(api):
    assert api().get("/api/v1/health").json() == {"status": "ok", "database": True}

