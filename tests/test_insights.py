"""Dashboard pemakaian, laporan Excel dan PPT, serta dashboard dan peringatan keamanan."""
import io
from collections import Counter
from datetime import UTC, datetime, time, timedelta
from uuid import uuid4

import pytest
from conftest import kode
from openpyxl import load_workbook
from pptx import Presentation
from sqlalchemy import delete, func, select, update

from medasst import reports, security, usage, worker
from medasst.config import settings
from medasst.db.models import AuditLog, Report, SecurityAlert, UsageEvent
from medasst.db.session import tenant_session
from medasst.features import today

HARI = today("Asia/Jakarta")


def catat(rs, fitur, tahap, jumlah, hari=0, jam=3, unit="unit", user=None, **x):
    """`jam` dalam UTC; 3 berarti pukul 10 WIB."""
    fac = rs.fac2 if unit == "unit2" else rs.fac
    kapan = datetime.combine(HARI - timedelta(days=hari), time(jam), UTC)
    with tenant_session(rs.ctx, rs.owner) as s:
        s.add_all([UsageEvent(organization_id=rs.org, facility_id=fac, unit_id=getattr(rs, unit), feature=fitur,
                              stage=tahap, event_key=uuid4().hex, user_id=user, role="doctor",
                              result="error" if tahap == "failed" else "ok", created_at=kapan, **x)
                   for _ in range(jumlah)])


def isi_contoh(rs):
    a, b = uuid4(), uuid4()
    catat(rs, "core.records", "registered", 20, hari=2, user=a)
    catat(rs, "core.records", "registered", 6, hari=1, jam=4, unit="unit_b", user=b)
    catat(rs, "core.records", "registered", 10, hari=9)
    catat(rs, "scribe.soap", "recording", 12, hari=2, user=a)
    catat(rs, "scribe.soap", "transcript", 3, hari=2)
    catat(rs, "scribe.soap", "approved", 8, hari=2, user=a, duration_ms=180_000, value=.25)
    catat(rs, "scribe.soap", "failed", 3, hari=2, error_code="TIMEOUT")


# ---------- penyamaran ----------
@pytest.mark.parametrize("nilai, hasil", [
    ([0, 5, 9], [0, 5, 9]), ([3, 7, 9], ["<5", "*", 9]), ([3, 2, 9], ["<5", "<5", 9]), ([3, 0, 0], ["<5", 0, 0]),
])
def test_angka_kecil_tidak_bisa_dihitung_balik(nilai, hasil):
    assert usage.mask_all(nilai) == hasil


def test_tabel_jam_tidak_bisa_dihitung_dari_jumlah_baris_dan_kolom():
    tabel = [[3, 9, 7, 0], [6, 8, 5, 0], [0, 0, 0, 0], [0, 0, 0, 2]]
    hasil = usage.mask_grid(tabel)
    assert hasil[0][0] == hasil[3][3] == "<5" and hasil[2] == [0, 0, 0, 0]
    for asli, garis in zip([*tabel, *zip(*tabel, strict=True)], [*hasil, *zip(*hasil, strict=True)], strict=True):
        assert sum(isinstance(x, str) for x in garis) != 1 or sum(asli) < 5
        assert all(x != "<5" or 0 < n < 5 for n, x in zip(asli, garis, strict=True))


def test_perubahan_tidak_dihitung_dari_angka_tersamar():
    assert usage.change(12, 10) == pytest.approx(.2)
    assert usage.change("<5", 10) is usage.change(10, "<5") is usage.change(10, 0) is None


# ---------- dashboard ----------
def test_dashboard_admin_rs(rs):
    isi_contoh(rs)
    rs.buka()
    admin = rs.masuk("facility_admin")
    d = admin.get(f"facilities/{rs.fac}/usage", params={"days": 7}).json()
    assert (d["registered"], d["recordings"], d["ai_notes"], d["active_users"], d["failed_jobs"]) == (26, 12, 8, 2, 3)
    assert (d["review_minutes"], d["edited_percent"]) == (3.0, 25.0)
    tahap = {x["key"]: x["count"] for f in d["features"] if f["feature"] == "scribe.soap" for x in f["stages"]}
    assert tahap["transcript"] == "<5" and tahap["recording"] == 12
    assert {x["unit"]["name"]: x["encounters"] for x in d["by_unit"]} == {"Poli Umum": 20, "Poli Gigi": 6}
    assert d["errors"] == [{"code": "TIMEOUT", "reason": "Layanan AI terlalu lama menjawab", "count": 3}]
    assert len(d["daily"]) == 7 and d["traffic"]["registered"][(HARI - timedelta(2)).weekday()][10] == 20
    assert d["traffic"]["by_hour"][10:12] == [20, 6] and sum(d["traffic"]["by_weekday"]) == 26
    assert "naik 160%" in d["highlights"][0]
    assert not any(k.startswith("cost") for k in d) and "docs.letters" not in str(d["features"])
    satu = admin.get(f"facilities/{rs.fac}/usage", params={"days": 7, "unit_id": str(rs.unit_b)}).json()
    assert satu["registered"] == 6 and satu["recordings"] == 0
    assert admin.get(f"facilities/{rs.fac2}/usage").status_code == 403
    assert admin.get(f"facilities/{rs.fac}/usage", params={"unit_id": str(rs.unit2)}).status_code == 404
    assert rs.masuk("doctor").get(f"facilities/{rs.fac}/usage").status_code == 403


def test_dashboard_admin_aplikasi(rs, monkeypatch):
    monkeypatch.setattr(settings, "usd_idr", 16_000)
    isi_contoh(rs)
    dev = rs.masuk(platform=True)
    d = dev.get("admin/usage", params={"facility_id": str(rs.fac), "days": 7}).json()
    assert d["registered"] == 26 and d["cost_usd"] == 0 and d["cost_idr"] == 0
    assert dev.get("admin/usage").status_code == 200
    assert rs.masuk("facility_admin").get("admin/usage").status_code == 403


def test_rekomendasi_menyebut_angka_dasar(rs):
    isi_contoh(rs)
    rs.buka(hari=5, quota=10)
    d = rs.masuk("facility_admin").get(f"facilities/{rs.fac}/usage", params={"days": 7}).json()
    saran = {x["action"]: x["basis"] for x in d["recommendations"]}
    assert "berakhir" in saran["Perpanjang paket SOAP otomatis"]
    assert saran["Periksa penyebab proses AI yang gagal"].startswith("3 proses gagal")


# ---------- laporan ----------
def minta(c, **x):
    r = c.post("reports", json={"date_from": str(HARI - timedelta(7)), "date_to": str(HARI - timedelta(1)), **x})
    assert r.status_code == 201, r.text
    berkas = c.get(r.json()["download_url"].removeprefix("/api/v1/"))
    assert berkas.status_code == 200 and r.json()["filename"] in berkas.headers["content-disposition"]
    return r.json(), io.BytesIO(berkas.content)


def teks_pptx(berkas):
    out = []
    for s in Presentation(berkas).slides:
        for x in s.shapes:
            if x.has_text_frame:
                out.append(x.text_frame.text)
            elif x.has_table:
                out += [c.text for r in x.table.rows for c in r.cells]
    return out


def test_excel_dan_ppt_sama_dengan_dashboard(rs):
    isi_contoh(rs)
    rs.buka()
    admin = rs.masuk("facility_admin")
    laporan, berkas = minta(admin, facility_id=str(rs.fac))
    wb = load_workbook(berkas)
    assert wb.sheetnames == ["Ringkasan", "Tren", "Per Poli", "Pemakaian Fitur", "Traffic", "Alur", "Mutu AI",
                             "Definisi dan Privasi"]
    assert [c.value for c in wb["Ringkasan"][5]] == ["Kunjungan terdaftar", 26, 10, pytest.approx(1.6)]
    assert "<5" in {c.value for r in wb["Alur"].rows for c in r}
    _, berkas = minta(admin, facility_id=str(rs.fac), format="pptx")
    p = Presentation(berkas)
    assert len(p.slides) == 10 and sum(x.has_chart for s in p.slides for x in s.shapes) >= 6
    berkas.seek(0)
    teks = teks_pptx(berkas)
    assert "26" in teks and any("naik 160%" in t for t in teks) and "Login gagal" in teks
    assert Counter(a.action for a in rs.baca(select(AuditLog))) >= Counter({"report.create": 2, "report.download": 2})
    assert rs.masuk("facility_admin").get(f"reports/{laporan['id']}").status_code == 404        # hanya pembuatnya


def test_laporan_kosong_tetap_dibuat(rs):
    admin = rs.masuk("facility_admin")
    _, berkas = minta(admin, facility_id=str(rs.fac), format="pptx")
    assert "Belum ada data pada periode ini." in "\n".join(teks_pptx(berkas))
    _, berkas = minta(admin, facility_id=str(rs.fac))
    assert load_workbook(berkas)["Ringkasan"]["A5"].value == "Kunjungan terdaftar"


def test_laporan_developer_dan_keamanan(rs):
    isi_contoh(rs)
    dev, admin = rs.masuk(platform=True), rs.masuk("facility_admin")
    _, berkas = minta(dev, facility_id=str(rs.fac))
    assert load_workbook(berkas).sheetnames[-2:] == ["Biaya", "Antar-RS"]
    _, berkas = minta(admin, kind="security", facility_id=str(rs.fac))
    assert load_workbook(berkas).sheetnames == ["Ringkasan", "Peringatan"]
    r = {"date_from": str(HARI - timedelta(3)), "date_to": str(HARI)}
    assert admin.post("reports", json={**r, "facility_id": str(rs.fac2)}).status_code == 403
    assert admin.post("reports", json={**r, "kind": "security", "format": "pptx"}).status_code == 422
    assert admin.post("reports", json={**r, "date_from": "2020-01-01"}).status_code == 422
    assert kode(admin.post("reports", json={**r, "date_to": str(HARI + timedelta(1))})) == (422, "INVALID_PERIOD")
    assert rs.masuk("manager").post("reports", json={**r, "kind": "security"}).status_code == 403


def test_laporan_kedaluwarsa_dihapus(rs):
    admin = rs.masuk("facility_admin")
    r, _ = minta(admin, facility_id=str(rs.fac))
    with tenant_session(rs.ctx, rs.owner) as s:
        s.execute(update(Report).where(Report.id == r["id"]).values(expires_at=func.now() - timedelta(minutes=1)))
    assert admin.get(f"reports/{r['id']}/download").status_code == 404
    worker.watch()
    assert rs.baca(select(Report)) == []


def test_nama_yang_mirip_rumus_tidak_dijalankan_excel():
    from openpyxl import Workbook
    ws = Workbook().active
    assert reports._sel(ws, 1, 1, '=HYPERLINK("http://x")').data_type == "s"


# ---------- keamanan ----------
def kejadian(rs, aktor, action, jumlah, result="ok", ip="10.9.9.9", target=None):
    with tenant_session(rs.ctx, rs.owner) as s:
        s.add_all([AuditLog(organization_id=rs.org, actor_id=aktor, actor_name="X", actor_role="", action=action,
                            target_type="t", target_id=target or uuid4(), result=result, detail={}, ip=ip,
                            user_agent="", correlation_id=uuid4()) for _ in range(jumlah)])


def test_peringatan_muncul_sekali_dan_ditindaklanjuti(rs):
    admin, dokter = rs.masuk("facility_admin"), rs.masuk("doctor", nama="dr. Ani")
    kejadian(rs, dokter.uid, "auth.login", 12, "failed")
    kejadian(rs, dokter.uid, "patient.view", 149)
    worker.watch()
    worker.watch()
    d = admin.get(f"facilities/{rs.fac}/security").json()
    assert d["failed_logins"] == 12 and d["patient_views"] == 149
    [a] = d["alerts"]
    assert (a["severity"], a["status"]) == ("SEV-3", "new") and a["title"].endswith("satu jam: dr. Ani")
    dev = rs.masuk(platform=True).get("admin/security").json()
    assert "dr. Ani" not in str(dev) and a["id"] in {x["id"] for x in dev["alerts"]}
    url = f"security-alerts/{a['id']}"
    assert kode(admin.patch(url, json={"status": "resolved"})) == (422, "REASON_REQUIRED")
    r = admin.patch(url, json={"status": "not_an_issue", "note": "lupa password baru"}).json()
    assert (r["status"], r["handled_by"]) == ("not_an_issue", "Tes facility_admin")
    assert dokter.get(f"facilities/{rs.fac}/security").status_code == 403
    assert admin.get(f"facilities/{rs.fac2}/security").status_code == 403
    assert rs.masuk("facility_admin", fac="fac2").patch(url, json={"status": "checking"}).status_code in (403, 404)


def test_serangan_ke_banyak_akun_dikirim_lewat_email(rs, monkeypatch):
    terkirim = []
    monkeypatch.setattr(settings, "smtp_host", "smtp.contoh.id")
    monkeypatch.setattr(worker.mailer, "send_alert", lambda *a: terkirim.append(a))
    admin = rs.masuk("facility_admin")
    for _ in range(5):
        kejadian(rs, rs.masuk("doctor").uid, "auth.login", 1, "failed", ip=f"192.0.2.{rs.org.int % 250}")
    worker.watch()
    assert [t[1] for t in terkirim if t[0] == f"{admin.uid.hex}@contoh.id"] == ["SEV-2"]


def test_batas_aturan_tidak_terpicu_di_bawahnya(rs):
    dokter = rs.masuk("doctor")
    pasien = uuid4()
    kejadian(rs, dokter.uid, "patient.view", 200, target=pasien)        # pasien yang sama berulang kali
    kejadian(rs, dokter.uid, "auth.login", 9, "failed")
    worker.watch()
    assert rs.baca(select(SecurityAlert)) == []


def test_log_audit_tidak_bisa_dihapus_lewat_dashboard(rs):
    from sqlalchemy.exc import DBAPIError
    with pytest.raises(DBAPIError, match="permission denied"), tenant_session(rs.ctx, rs.pg) as s:
        s.execute(delete(AuditLog))
    assert set(security.LABEL) >= {"failed_logins", "denied", "without_mfa", "support_access"}
