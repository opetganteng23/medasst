"""Catatan SOAP, aturan keselamatan, persetujuan, koreksi, dokumen, dan ekspor."""
from copy import deepcopy
from uuid import uuid4

import pytest
from conftest import Akun, kode
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from test_encounters import TRIASE, pindah

from medasst import evidence, safety, soap
from medasst.db.models import AuditLog, Encounter, Note, NoteRevision, UsageEvent
from medasst.db.session import tenant_session

SUMBER = {"source_type": "MANUAL", "source_id": "", "bukti": "", "perlu_konfirmasi": False}


def isian(label, nilai, **kw):
    return {"label": label, "nilai": nilai, **SUMBER, **kw}


def dx(nama="ISPA", kode_="J06.9", **kw):
    return {"nama": nama, "jenis": "kerja", "diucapkan_dokter": True, "icd10_kode": kode_, "icd10_nama": "",
            **SUMBER, **kw}


def obat(nama="Parasetamol", **kw):
    return {"nama_obat": nama, "kekuatan": "500 mg", "dosis": "1 tablet", "frekuensi": "3x sehari", "rute": "oral",
            "durasi": "3 hari", "jumlah": None, "instruksi": None, **SUMBER, **kw}


def konsultasi(rs, dokter, triase=TRIASE, **pasien):
    e = rs.kunjungan(dokter, **pasien)
    perawat = rs.masuk("nurse")
    perawat.put(f"encounters/{e['id']}/triage", json=triase)
    assert perawat.post(f"encounters/{e['id']}/triage/confirm").status_code == 200
    assert pindah(dokter, e, "KONSULTASI").status_code == 200
    return e


def KOSONG_AI():
    return deepcopy(soap.KOSONG)


def tulis(dokter, e, *, diagnosis=None, resep=None):
    """Draf manual yang sudah lengkap."""
    n = dokter.post(f"encounters/{e['id']}/notes").json()
    n["soap"]["assessment"]["diagnosis"] = [dx()] if diagnosis is None else diagnosis
    n["soap"]["plan"]["resep"] = [obat()] if resep is None else resep
    return simpan(dokter, n)


def simpan(c, n):
    r = c.patch(f"notes/{n['id']}", json={"version": n["version"], "soap": n["soap"]})
    assert r.status_code == 200, r.text
    return r.json()


def setujui(c, n, password=Akun.PASSWORD, version=None):
    return c.post(f"notes/{n['id']}/approve", json={"version": version or n["version"], "password": password})


def aturan(n):
    return {f["rule"] for f in n["findings"]}


def test_catatan_manual_sampai_disetujui(rs):
    dokter = rs.masuk("doctor", nama="dr. Ani")
    e = konsultasi(rs, dokter)
    n = dokter.post(f"encounters/{e['id']}/notes").json()
    assert (n["status"], n["origin"], n["version"]) == ("DRAFT", "MANUAL", 1)
    assert n["soap"]["objective"]["tanda_vital"][0]["nilai"] == "120/80 mmHg"
    assert n["soap"]["subjective"]["keluhan_utama"]["bukti_valid"] is True
    assert dokter.post(f"encounters/{e['id']}/notes").json()["id"] == n["id"]        # tidak dobel
    assert aturan(n) == {"SAF-010"}
    assert kode(setujui(dokter, n)) == (409, "NOTE_BLOCKED")
    n = tulis(dokter, e)
    assert (n["status"], n["version"], n["findings"]) == ("IN_REVIEW", 2, [])
    assert kode(setujui(dokter, n, "salah")) == (403, "WRONG_PASSWORD")
    assert kode(setujui(dokter, n, version=1)) == (409, "NOTE_VERSION_CONFLICT")
    jadi = setujui(dokter, n).json()
    assert (jadi["status"], jadi["approved_by"]) == ("APPROVED", "dr. Ani")
    assert setujui(dokter, n).json()["approved_at"] == jadi["approved_at"]           # tertekan dua kali
    k = dokter.get(f"encounters/{e['id']}").json()
    assert (k["status"], k["note_id"]) == ("SELESAI", n["id"])
    assert kode(dokter.patch(f"notes/{n['id']}", json={"version": 2, "soap": n["soap"]})) == (409, "NOTE_LOCKED")
    assert [r.version for r in rs.baca(select(NoteRevision).order_by(NoteRevision.version))] == [1, 2]
    assert Akun.PASSWORD not in str([a.detail for a in rs.baca(select(AuditLog))])


def test_dua_penyunting_tidak_saling_menimpa(rs):
    dokter = rs.masuk("doctor")
    n = tulis(dokter, konsultasi(rs, dokter))
    simpan(dokter, n)
    r = dokter.patch(f"notes/{n['id']}", json={"version": n["version"], "soap": n["soap"]})
    assert kode(r) == (409, "NOTE_VERSION_CONFLICT") and r.json()["error"]["fields"]["version"] == n["version"] + 1


def test_bentuk_yang_salah_ditolak(rs):
    dokter = rs.masuk("doctor")
    n = dokter.post(f"encounters/{konsultasi(rs, dokter)['id']}/notes").json()
    n["soap"]["plan"]["resep"] = [{"nama_obat": "x", "bukti": ""}]
    assert kode(dokter.patch(f"notes/{n['id']}", json={"version": 1, "soap": n["soap"]})) == (422, "VALIDATION_ERROR")
    assert kode(dokter.patch(f"notes/{n['id']}", json={"version": 1, "soap": {}})) == (422, "VALIDATION_ERROR")


def test_hanya_dokter_yang_menangani(rs):
    dokter, lain, perawat = rs.masuk("doctor"), rs.masuk("doctor"), rs.masuk("nurse")
    n = tulis(dokter, konsultasi(rs, dokter))
    assert kode(lain.patch(f"notes/{n['id']}", json={"version": 2, "soap": n["soap"]})) == (403, "NOT_ATTENDING")
    assert kode(setujui(lain, n)) == (403, "NOT_ATTENDING")
    assert setujui(perawat, n).status_code == 403
    assert perawat.get(f"notes/{n['id']}").status_code == 403                         # belum disetujui
    assert perawat.get(f"encounters/{n['encounter_id']}").json()["note_id"] is None
    setujui(dokter, n)
    assert perawat.get(f"notes/{n['id']}").json()["status"] == "APPROVED"
    assert rs.masuk("doctor", unit="unit_b").get(f"notes/{n['id']}").status_code == 403
    assert rs.masuk("doctor", fac="fac2", unit="unit2").get(f"notes/{n['id']}").status_code == 404
    assert rs.masuk("facility_admin").get(f"notes/{n['id']}").status_code == 403


def test_alergi_hanya_dilewati_dengan_alasan_dan_berlaku_untuk_obat_itu_saja(rs):
    dokter = rs.masuk("doctor")
    triase = {**TRIASE, "allergy_status": "present", "allergies": [{"substance": "Penisilin", "reaction": "ruam"}]}
    n = tulis(dokter, konsultasi(rs, dokter, triase), resep=[obat("Amoksisilin")])
    f = next(f for f in n["findings"] if f["rule"] == "SAF-004")
    assert f["blocking"] and f["severity"] == "critical"
    assert kode(setujui(dokter, n)) == (409, "NOTE_BLOCKED")
    url = f"safety-findings/{f['id']}/resolve"
    assert dokter.post(url, json={"note_id": n["id"], "reason": " "}).status_code == 422
    n = dokter.post(url, json={"note_id": n["id"], "reason": "Sudah pernah minum tanpa reaksi"}).json()
    assert n["findings"][0]["resolution"]["reason"].startswith("Sudah")
    n["soap"]["plan"]["resep"].append(obat("Ampisilin"))
    n = simpan(dokter, n)
    assert [bool(f["resolution"]) for f in n["findings"] if f["rule"] == "SAF-004"].count(False) == 1
    n["soap"]["plan"]["resep"].pop()
    n = setujui(dokter, simpan(dokter, n)).json()
    assert n["status"] == "APPROVED" and n["findings"][0]["resolution"]
    assert ("core.safety", "resolved") in {(u.feature, u.stage) for u in rs.baca(select(UsageEvent))}


def test_temuan_yang_tidak_boleh_dilewati(rs):
    dokter = rs.masuk("doctor")
    n = tulis(dokter, konsultasi(rs, dokter), diagnosis=[dx("Hamil", "O80.0")])
    f = next(f for f in n["findings"] if f["rule"] == "SAF-009")
    r = dokter.post(f"safety-findings/{f['id']}/resolve", json={"note_id": n["id"], "reason": "tidak apa-apa"})
    assert kode(r) == (409, "NOT_BYPASSABLE")
    assert dokter.post(f"safety-findings/{uuid4()}/resolve",
                       json={"note_id": n["id"], "reason": "tidak apa-apa"}).status_code == 404


def test_isian_palsu_mengaku_dari_ai(rs):
    """Browser tidak bisa menandai ketikannya sebagai isian AI yang berbukti."""
    dokter = rs.masuk("doctor")
    n = dokter.post(f"encounters/{konsultasi(rs, dokter)['id']}/notes").json()
    n["soap"]["plan"]["edukasi"] = [isian("Edukasi", "Istirahat", source_type="TRANSCRIPT_SEGMENT", source_id="seg-1",
                                          bukti="istirahat", bukti_valid=True)]
    n["soap"]["objective"]["tanda_vital"][0]["nilai"] = "130/80 mmHg"
    s = simpan(dokter, n)["soap"]
    for x in (s["plan"]["edukasi"][0], s["objective"]["tanda_vital"][0]):
        assert (x["source_type"], x["bukti_valid"]) == ("MANUAL", None)


def test_koreksi_menyimpan_versi_lama(rs):
    dokter = rs.masuk("doctor")
    e = konsultasi(rs, dokter)
    lama = setujui(dokter, tulis(dokter, e)).json()
    assert dokter.post(f"notes/{lama['id']}/copied").status_code == 204
    kunci = {"Idempotency-Key": uuid4().hex}
    baru = dokter.post(f"notes/{lama['id']}/amend", json={"reason": "salah dosis"}, headers=kunci).json()
    assert dokter.post(f"notes/{lama['id']}/amend", json={"reason": "salah dosis"},
                       headers=kunci).json()["id"] == baru["id"]
    assert kode(dokter.post(f"notes/{lama['id']}/amend", json={"reason": "salah lagi"})) == (409, "AMENDMENT_OPEN")
    assert baru["previous_id"] == lama["id"] and baru["simrs_outdated"]
    assert dokter.get(f"notes/{lama['id']}").json()["status"] == "APPROVED"           # masih berlaku
    baru["soap"]["plan"]["resep"][0]["dosis"] = "2 tablet"
    baru = setujui(dokter, simpan(dokter, baru)).json()
    assert baru["status"] == "APPROVED" and baru["simrs_outdated"]
    lama = dokter.get(f"notes/{lama['id']}").json()
    assert (lama["status"], lama["next_id"]) == ("AMENDED", baru["id"])
    assert lama["soap"]["plan"]["resep"][0]["dosis"] == "1 tablet"
    assert len(dokter.get(f"encounters/{e['id']}/notes").json()["items"]) == 2


def test_dibatalkan_lalu_ditulis_ulang(rs):
    dokter = rs.masuk("doctor")
    e = konsultasi(rs, dokter)
    n = setujui(dokter, tulis(dokter, e)).json()
    assert dokter.post(f"notes/{n['id']}/void", json={"reason": "salah pasien"}).json()["status"] == "VOIDED"
    assert kode(dokter.get(f"notes/{n['id']}/copy-text")) == (409, "NOT_APPROVED")
    baru = tulis(dokter, e)
    assert baru["id"] != n["id"] and setujui(dokter, baru).json()["status"] == "APPROVED"


def test_catatan_final_terkunci_di_database(rs):
    dokter = rs.masuk("doctor")
    n = setujui(dokter, tulis(dokter, konsultasi(rs, dokter))).json()
    for ubah in ({"soap": {}}, {"status": "DRAFT"}, {"approved_at": None}):
        with pytest.raises(DBAPIError, match="final"), tenant_session(rs.ctx, rs.pg) as s:
            s.execute(update(Note).where(Note.id == n["id"]).values(**ubah))
    with pytest.raises(DBAPIError, match="permission denied"), tenant_session(rs.ctx, rs.pg) as s:
        s.execute(text("DELETE FROM notes"))


def test_teks_untuk_simrs(rs):
    dokter = rs.masuk("doctor", nama="dr. Ani")
    n = tulis(dokter, konsultasi(rs, dokter))
    assert kode(dokter.get(f"notes/{n['id']}/copy-text")) == (409, "NOT_APPROVED")
    setujui(dokter, n)
    r = dokter.get(f"notes/{n['id']}/copy-text").json()
    assert r["text"].startswith(f"Pasien: Budi Santoso | No. RM: {r['mrn']} | Tgl lahir: 01-05-1980")
    assert "- Parasetamol 500 mg: 1 tablet, 3x sehari, oral, 3 hari" in r["text"]
    assert "Keluhan utama:\n- Batuk" in r["text"]
    assert "Riwayat obat:" not in r["text"] and "Disetujui dr. Ani" in r["text"]


def test_surat_dan_resep(rs):
    dokter = rs.masuk("doctor", nama="dr. Ani")
    e = konsultasi(rs, dokter)
    url = f"encounters/{e['id']}/documents"
    n = tulis(dokter, e)
    assert kode(dokter.post(url, json={"kind": "prescription"})) == (409, "NOT_APPROVED")
    setujui(dokter, n)
    r = dokter.post(url, json={"kind": "prescription"}).json()
    assert "R/ Parasetamol 500 mg" in r["body"]
    sakit = {"kind": "sick_leave", "fields": {"starts_on": "2026-12-22", "days": 3}}
    assert kode(dokter.post(url, json=sakit)) == (403, "FEATURE_NOT_ENTITLED")
    rs.buka("docs.letters")
    r = dokter.post(url, json=sakit).json()
    assert "mulai 22-12-2026 sampai 24-12-2026" in r["body"] and "ISPA" not in r["body"]
    assert kode(dokter.post(url, json={"kind": "sick_leave", "fields": {"days": 99}})) == (422, "VALIDATION_ERROR")
    r = dokter.post(url, json={"kind": "referral", "fields": {"to": "Poli Paru", "reason": "Batuk lama"}}).json()
    assert "- ISPA (J06.9)" in r["body"] and "Alergi:\n- Tidak ada" in r["body"]
    assert dokter.post(f"documents/{r['id']}/printed").status_code == 204
    assert len(dokter.get(url).json()["items"]) == 3
    assert rs.masuk("doctor", unit="unit_b").get(f"documents/{r['id']}").status_code == 403
    assert "document.print" in {a.action for a in rs.baca(select(AuditLog))}


def test_riwayat_pasien_hanya_catatan_yang_disetujui(rs):
    dokter = rs.masuk("doctor", nama="dr. Ani")
    e = konsultasi(rs, dokter)
    n = tulis(dokter, e)
    url = f"patients/{e['patient']['id']}/history"
    assert dokter.get(url).json()["items"] == []
    setujui(dokter, n)
    [r] = dokter.get(url).json()["items"]
    assert (r["doctor"], r["diagnoses"], r["medications"]) == ("dr. Ani", ["J06.9 ISPA"],
                                                               ["Parasetamol 500 mg 3x sehari"])
    assert rs.masuk("registration").get(url).status_code == 403


def test_ekspor_rekam_medis_tidak_bergantung_paket(rs):
    dokter, rm = rs.masuk("doctor"), rs.masuk("medical_records", unit=None)
    e = konsultasi(rs, dokter)
    setujui(dokter, tulis(dokter, e))
    hari = rs.baca(select(Encounter.visit_date))[0].isoformat()
    rentang = {"date_from": hari, "date_to": hari}
    r = rm.get("exports/records", params=rentang)
    assert r.status_code == 200, r.text
    [k] = r.json()["encounters"]
    assert k["notes"][0]["soap"]["assessment"]["diagnosis"][0]["nama"] == "ISPA" and k["triage"][0]["confirmed_at"]
    assert r.json()["patients"][0]["full_name"] == "Budi Santoso"
    assert dokter.get("exports/records", params=rentang).status_code == 403
    assert kode(rm.get("exports/records", params={"date_from": "2020-01-01", "date_to": "2026-01-01"})) == (
        422, "INVALID_PERIOD")
    assert "record.export" in {a.action for a in rs.baca(select(AuditLog))}


def test_pencarian_icd10(rs):
    dokter = rs.masuk("doctor")
    assert dokter.get("terminology/icd10", params={"q": "J06"}).json()["items"][0]["code"].startswith("J06")
    assert dokter.get("terminology/icd10", params={"q": "j"}).json()["items"] == []


# ---------- aturan, tanpa database ----------
def periksa(vital=None, segmen=(), triase=None, **ctx):
    def jalankan(ubah):
        s = deepcopy(soap.KOSONG)
        s["subjective"]["keluhan_utama"] = isian("Keluhan utama", "Batuk")
        s["assessment"]["diagnosis"] = [dx()]
        ubah(s)
        evidence.attach(s, list(segmen), triase)
        return {f["rule"]: f for f in safety.evaluate(uuid4(), s, safety.Context(
            **{"allergy_status": "none", "sex": "male", **ctx}))}
    return jalankan


@pytest.mark.parametrize("label, nilai, rule", [
    ("Tekanan darah", "120/80 mmHg", None), ("TD", "120 per 80", None), ("Tekanan darah", "tinggi", "SAF-005"),
    ("Tekanan darah", "20/80", "SAF-015"), ("Tekanan darah", "80/120", "SAF-015"), ("Suhu", "38,5 °C", None),
    ("Suhu", "385", "SAF-015"), ("Nadi", "cepat", "SAF-005"), ("SpO2", "98%", None), ("Lingkar perut", "besar", None),
])
def test_aturan_tanda_vital(label, nilai, rule):
    r = periksa()(lambda s: s["objective"]["tanda_vital"].append(isian(label, nilai)))
    assert set(r) == ({rule} if rule else set())


@pytest.mark.parametrize("item, rule", [
    (obat(kekuatan=None), "SAF-003"), (obat(frekuensi="sering"), "SAF-003"), (obat(dosis=" "), "SAF-003"),
    (obat(perlu_konfirmasi=True), "SAF-016"), (obat(instruksi="[perlu konfirmasi dokter]"), "SAF-016"),
    (obat("Ibuprofen"), None),
])
def test_aturan_resep(item, rule):
    r = periksa()(lambda s: s["plan"]["resep"].append(item))
    assert set(r) == ({rule} if rule else set())


def test_aturan_alergi_dari_catatan_dan_data_pasien():
    def tambah(s):
        s["plan"]["resep"].append(obat("Ibuprofen"))
    assert "SAF-004" in periksa(allergies=["NSAID"])(tambah)
    assert "SAF-004" in periksa(allergies=["ibuprofen"])(tambah)
    assert "SAF-004" not in periksa(allergies=["udang"])(tambah)
    assert "SAF-007" in periksa(allergy_status="unknown")(tambah)

    def dari_catatan(s):
        tambah(s)
        s["subjective"]["alergi"].append(isian("Alergi", "NSAID"))
    assert "SAF-004" in periksa()(dari_catatan)


def test_aturan_diagnosis():
    def ganti(*d):
        return lambda s: s["assessment"].update(diagnosis=list(d))
    assert set(periksa()(ganti(dx(kode_="J6")))) == {"SAF-013"}
    assert set(periksa()(ganti(dx(kode_="")))) == {"SAF-014"}
    assert set(periksa()(ganti())) == {"SAF-010"}
    seg = [{"id": "seg-1", "text": "Ini infeksi saluran napas.", "start_ms": 0, "end_ms": 900}]
    ai = {"source_type": "TRANSCRIPT_SEGMENT", "source_id": "seg-1", "bukti": "infeksi saluran napas"}
    assert set(periksa(segmen=seg)(ganti(dx(**ai)))) == set()
    assert set(periksa(segmen=seg)(ganti(dx(**ai, diucapkan_dokter=False)))) == {"SAF-002"}
    assert set(periksa(segmen=seg)(ganti(dx(**{**ai, "bukti": "radang paru"})))) == {"SAF-001"}


def test_beda_dari_triase_dan_obat_ganda():
    def ubah(s):
        s["objective"]["tanda_vital"].append(isian("Nadi", "90 x/menit"))
        s["plan"]["resep"] += [obat(), obat("parasetamol 500 mg")]
    r = periksa(vitals={"pulse": 80.0})(ubah)
    assert set(r) == {"SAF-006", "SAF-008"} and not any(f["blocking"] for f in r.values())
