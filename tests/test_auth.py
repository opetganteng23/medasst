"""Login, sesi, dan password lewat API."""
from datetime import timedelta
from uuid import uuid4

import pytest
from conftest import kode
from sqlalchemy import func, select, text, update

from medasst.auth import mailer, passwords, service
from medasst.auth.cli import buat_admin
from medasst.config import settings
from medasst.db.models import AuthSession, LoginFailure, PasswordToken, User
from medasst.db.session import lookup_session, tenant_session

BARU = "payung hijau di teras rumah"
AUTH = "/api/v1/auth"


def masuk(c, akun, password=None):
    r = c.post(f"{AUTH}/login", json={"email": akun.email, "password": password or akun.PASSWORD})
    if r.status_code == 200:
        c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return r


def ubah(akun, pg, model, **nilai):
    with tenant_session(akun.ctx, pg) as s:
        s.execute(update(model).values(**nilai))


def undang(akun, pg):
    with tenant_session(akun.ctx, pg) as s:
        return service.new_token(s, s.get(User, akun.id), "invite")


def test_masuk_dan_keluar(api, akun):
    c = api()
    r = masuk(c, akun)
    assert r.status_code == 200
    cookie = r.headers["set-cookie"]
    for sifat in ("__Host-medasst=", "HttpOnly", "Secure", "SameSite=strict", "Path=/"):
        assert sifat in cookie
    assert r.headers["cache-control"] == "no-store"
    me = c.get(f"{AUTH}/me").json()
    assert me == r.json()
    assert me["user"]["email"] == akun.email and me["organization"]["name"] == "RS Contoh"
    assert me["memberships"] == [{"role": "organization_admin", "facility": None, "unit": None}]
    curian = dict(c.cookies)
    assert c.post(f"{AUTH}/logout").status_code == 204
    assert not c.cookies
    # Cookie yang sempat disalin juga mati, bukan hanya dihapus dari browser.
    d = api()
    d.cookies.update(curian)
    assert kode(d.get(f"{AUTH}/me")) == (401, "NOT_AUTHENTICATED")


def test_database_hanya_menyimpan_hash(api, akun, pg):
    c = api()
    masuk(c, akun)
    token = c.cookies["__Host-medasst"]
    with tenant_session(akun.ctx, pg) as s:
        assert s.scalar(select(User.password_hash)).startswith("$argon2id$")
        assert token not in s.scalar(select(AuthSession.token_hash))


def test_kegagalan_tidak_membocorkan_email_terdaftar(api, akun, pg):
    salah = masuk(api(), akun, "password yang keliru")
    tak_ada = api().post(f"{AUTH}/login", json={"email": "tidak@ada.id", "password": "password yang keliru"})
    ubah(akun, pg, User, status="disabled")
    nonaktif = masuk(api(), akun)
    for r in (salah, tak_ada, nonaktif):
        assert kode(r) == (401, "INVALID_CREDENTIALS")
    assert salah.json()["error"]["message"] == tak_ada.json()["error"]["message"]


def test_password_tidak_diulang_di_galat(api):
    r = api().post(f"{AUTH}/login", json={"email": "a", "password": ["rahasiaku"]})
    assert kode(r) == (422, "VALIDATION_ERROR")
    assert "rahasiaku" not in r.text and set(r.json()["error"]["fields"]) == {"email", "password"}


def test_batas_per_email_dan_alamat(api, akun):
    for _ in range(service.MAX_EMAIL_IP):
        assert masuk(api("10.1.0.1"), akun, "salah").status_code == 401
    r = masuk(api("10.1.0.1"), akun)
    assert kode(r) == (429, "TOO_MANY_ATTEMPTS") and r.headers["retry-after"] == "900"
    assert masuk(api("10.1.0.2"), akun).status_code == 200     # orang iseng tidak mengunci pemilik akun


def test_batas_per_alamat_untuk_banyak_email(api, monkeypatch):
    monkeypatch.setattr(service, "MAX_IP", 3)
    c = api("10.2.0.1")
    status = [c.post(f"{AUTH}/login", json={"email": f"{i}@contoh.id", "password": "x"}).status_code for i in range(4)]
    assert status == [401, 401, 401, 429]


def test_batas_per_email_dari_banyak_alamat(api, akun, monkeypatch):
    monkeypatch.setattr(service, "MAX_EMAIL", 3)
    assert [masuk(api(f"10.3.0.{i}"), akun, "x").status_code for i in range(4)] == [401, 401, 401, 429]


def test_catatan_gagal_tidak_terbaca_tanpa_kunci(api, akun, pg):
    masuk(api("10.4.0.1"), akun, "salah")
    with tenant_session(akun.ctx, pg) as s:
        assert s.scalar(select(func.count()).select_from(LoginFailure)) == 0


def test_csrf_dan_asal_permintaan(api, akun):
    c = api()
    masuk(c, akun)
    benar = c.headers.pop("X-CSRF-Token")
    assert kode(c.post(f"{AUTH}/logout")) == (403, "CSRF_FAILED")
    assert kode(c.post(f"{AUTH}/logout", headers={"X-CSRF-Token": "salah"})) == (403, "CSRF_FAILED")
    jahat = {"X-CSRF-Token": benar, "Origin": "https://jahat.example"}
    assert kode(c.post(f"{AUTH}/logout", headers=jahat)) == (403, "CROSS_ORIGIN")
    login = {"email": akun.email, "password": akun.PASSWORD}
    assert kode(api().post(f"{AUTH}/login", json=login, headers={"Sec-Fetch-Site": "cross-site"})) == (
        403, "CROSS_ORIGIN")
    assert c.post(f"{AUTH}/logout", headers={"X-CSRF-Token": benar, "Origin": "https://testserver"}).status_code == 204


@pytest.mark.parametrize("nilai", [
    {"expires_at": func.now()}, {"last_seen_at": func.now() - timedelta(minutes=61)}])
def test_sesi_kedaluwarsa(api, akun, pg, nilai):
    c = api()
    masuk(c, akun)
    ubah(akun, pg, AuthSession, **nilai)
    assert c.get(f"{AUTH}/me").status_code == 401


def test_akun_dinonaktifkan_langsung_keluar(api, akun, pg):
    c = api()
    masuk(c, akun)
    ubah(akun, pg, User, status="disabled")
    assert c.get(f"{AUTH}/me").status_code == 401


def test_cabut_sesi_perangkat_lain(api, akun, pg, pg_owner):
    a, b = api(), api()
    masuk(a, akun)
    masuk(b, akun)
    sesi = a.get(f"{AUTH}/sessions").json()["items"]
    assert sorted(x["current"] for x in sesi) == [False, True]
    lain = next(x["id"] for x in sesi if not x["current"])
    assert a.delete(f"{AUTH}/sessions/{lain}").status_code == 204
    assert b.get(f"{AUTH}/me").status_code == 401 and a.get(f"{AUTH}/me").status_code == 200

    from conftest import Akun
    asing, x = Akun(pg, pg_owner), api()
    masuk(x, asing)
    milik_a = next(s["id"] for s in a.get(f"{AUTH}/sessions").json()["items"])
    assert kode(x.delete(f"{AUTH}/sessions/{milik_a}")) == (404, "NOT_FOUND")
    assert a.get(f"{AUTH}/me").status_code == 200


def test_ganti_password(api, akun):
    a, b = api(), api()
    masuk(a, akun)
    masuk(b, akun)

    def ganti(lama, baru):
        return a.post(f"{AUTH}/password/change", json={"current_password": lama, "new_password": baru})
    assert kode(ganti("salah", BARU)) == (403, "WRONG_PASSWORD")
    assert kode(ganti(akun.PASSWORD, "pendek")) == (422, "WEAK_PASSWORD")
    assert ganti(akun.PASSWORD, BARU).status_code == 204
    assert a.get(f"{AUTH}/me").status_code == 200 and b.get(f"{AUTH}/me").status_code == 401
    assert masuk(api(), akun).status_code == 401 and masuk(api(), akun, BARU).status_code == 200


def test_tebak_password_lewat_ganti_password_dibatasi(api, akun):
    c = api("10.5.0.1")
    masuk(c, akun)
    isi = {"current_password": "salah", "new_password": BARU}
    status = [c.post(f"{AUTH}/password/change", json=isi).status_code for _ in range(service.MAX_EMAIL_IP + 1)]
    assert status == [403] * service.MAX_EMAIL_IP + [429]


def test_lupa_password(api, akun, pg, monkeypatch):
    terkirim = []
    monkeypatch.setattr(mailer, "send_reset", lambda email, token: terkirim.append((email, token)))
    c = api()
    masuk(c, akun)
    assert kode(api().post(f"{AUTH}/password/forgot", json={"email": akun.email})) == (503, "EMAIL_NOT_READY")
    monkeypatch.setattr(settings, "smtp_host", "smtp.contoh.id")
    ada = api().post(f"{AUTH}/password/forgot", json={"email": akun.email})
    tak_ada = api().post(f"{AUTH}/password/forgot", json={"email": "tidak@ada.id"})
    assert (ada.status_code, ada.json()) == (tak_ada.status_code, tak_ada.json())
    api().post(f"{AUTH}/password/forgot", json={"email": akun.email})      # permintaan beruntun diabaikan
    [(email, token)] = terkirim
    assert email == akun.email

    def reset(sandi):
        return api().post(f"{AUTH}/password/reset", json={"token": token, "password": sandi})
    assert kode(reset("pendek")) == (422, "WEAK_PASSWORD")      # tautan belum hangus karena salah ketik
    assert reset(BARU).status_code == 204
    assert kode(reset(BARU)) == (400, "INVALID_TOKEN")
    assert c.get(f"{AUTH}/me").status_code == 401 and masuk(api(), akun, BARU).status_code == 200


def test_tautan_kedaluwarsa_atau_digantikan(api, akun, pg):
    lama = service.request_reset(akun.email, pg)
    baru = service.request_reset(akun.email, pg)
    with pytest.raises(service.ApiError, match="tidak berlaku"):
        service.redeem_token(lama, BARU, pg)
    ubah(akun, pg, PasswordToken, expires_at=func.now())
    with pytest.raises(service.ApiError, match="tidak berlaku"):
        service.redeem_token(baru, BARU, pg)


def test_undangan(api, akun, pg):
    ubah(akun, pg, User, status="invited", password_hash=None)
    assert masuk(api(), akun).status_code == 401
    assert service.request_reset(akun.email, pg) is None
    service.redeem_token(undang(akun, pg), BARU, pg)
    assert masuk(api(), akun, BARU).status_code == 200


def test_undangan_tidak_menghidupkan_akun_nonaktif(akun, pg):
    token = undang(akun, pg)
    ubah(akun, pg, User, status="disabled")
    with pytest.raises(service.ApiError, match="tidak berlaku"):
        service.redeem_token(token, BARU, pg)


def test_pencarian_login_hanya_membuka_satu_pengguna(akun, pg):
    with lookup_session(pg, login_email=akun.email) as s:
        assert s.scalars(select(User.email)).all() == [akun.email]
        assert s.scalars(select(AuthSession)).all() == []
        assert s.execute(text("UPDATE users SET full_name = 'x'")).rowcount == 0


@pytest.mark.parametrize("sandi, boleh", [
    ("pendek", False), ("password12345", False), ("aaaaaaaaaaaaaa", False), ("dokterdewi123", False),
    ("x" * 129, False), ("kopi susu sore hari", True)])
def test_aturan_password(sandi, boleh):
    assert (passwords.problem(sandi, "dokterdewi@contoh.id") is None) is boleh


def test_buat_admin_menolak_email_ganda(akun, pg):
    with pytest.raises(ValueError, match="sudah terdaftar"):
        buat_admin(akun.ctx.organization_id, akun.email, "Lain", BARU, pg)
    with pytest.raises(ValueError, match="Organisasi tidak ditemukan"):
        buat_admin(uuid4(), "baru@contoh.id", "Lain", BARU, pg)


def test_tanpa_database_prototipe_tetap_jalan(client):
    assert client.get("/").status_code == client.get("/masuk").status_code == 200
    assert client.get("/api/status").status_code == 200
    assert kode(client.get(f"{AUTH}/me")) == (503, "DATABASE_NOT_READY")
