"""Kunjungan, persetujuan rekaman, dan triase."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import kode
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from medasst.db.models import Consent, Encounter, EncounterEvent, UsageEvent
from medasst.db.session import tenant_session

VITAL = {"systolic": {"value": 120, "source": "MANUAL"}, "diastolic": {"value": 80, "source": "MANUAL"}}
TRIASE = {"vitals": VITAL, "chief_complaint": {"value": "Batuk", "source": "MANUAL"}, "allergy_status": "none"}


def pindah(c, e, ke, reason=None):
    return c.post(f"encounters/{e['id']}/transitions", json={"to": ke, "reason": reason})


def test_alur_manual_sampai_konsultasi(rs):
    dokter, perawat = rs.masuk("doctor", nama="dr. Ani"), rs.masuk("nurse")
    e = rs.kunjungan(dokter)
    assert (e["queue_no"], e["status"], e["consent"], e["doctor"]["full_name"]) == (
        "001", "TERDAFTAR", "granted", "dr. Ani")
    assert e["triage"] is None and e["consents"][0]["given_by"] == "Budi"
    r = perawat.put(f"encounters/{e['id']}/triage", json=TRIASE).json()
    assert r["status"] == "TRIASE" and r["triage"]["vitals"]["systolic"]["value"] == 120
    r = perawat.post(f"encounters/{e['id']}/triage/confirm").json()
    assert r["status"] == "MENUNGGU_DOKTER" and r["triage"]["confirmed_by"] == "Tes nurse"
    assert dokter.get(f"patients/{e['patient']['id']}").json()["allergy_status"] == "none"
    assert pindah(dokter, e, "KONSULTASI").json()["status"] == "KONSULTASI"
    assert kode(perawat.put(f"encounters/{e['id']}/triage", json=TRIASE)) == (409, "TRIAGE_CLOSED")
    assert [x.to_status for x in rs.baca(select(EncounterEvent).order_by(EncounterEvent.created_at))] == [
        "TRIASE", "MENUNGGU_DOKTER", "KONSULTASI"]
    assert {(x.feature, x.stage) for x in rs.baca(select(UsageEvent))} == {
        ("core.records", "registered"), ("scribe.soap", "consent")}


def test_triase_dilewati_dengan_alasan(rs):
    dokter, petugas = rs.masuk("doctor"), rs.masuk("registration")
    e = rs.kunjungan(dokter)
    assert kode(pindah(petugas, e, "MENUNGGU_DOKTER")) == (422, "REASON_REQUIRED")
    r = pindah(petugas, e, "MENUNGGU_DOKTER", "kontrol rutin").json()
    assert (r["status"], r["triage_skipped_reason"]) == ("MENUNGGU_DOKTER", "kontrol rutin")


def test_perpindahan_yang_dilarang(rs):
    dokter, perawat, petugas = rs.masuk("doctor"), rs.masuk("nurse"), rs.masuk("registration")
    e = rs.kunjungan(dokter)
    assert kode(pindah(dokter, e, "KONSULTASI")) == (409, "INVALID_TRANSITION")
    assert kode(pindah(dokter, e, "SELESAI")) == (409, "INVALID_TRANSITION")
    pindah(petugas, e, "MENUNGGU_DOKTER", "kontrol rutin")
    assert kode(pindah(perawat, e, "KONSULTASI")) == (403, "FORBIDDEN")
    assert pindah(rs.masuk("medical_records"), e, "BATAL", "salah input").status_code == 403
    assert pindah(dokter, e, "KONSULTASI").status_code == 200
    assert kode(pindah(petugas, e, "BATAL", "pasien pulang")) == (403, "FORBIDDEN")
    assert pindah(dokter, e, "BATAL", "pasien pulang").json()["status"] == "BATAL"
    assert kode(pindah(dokter, e, "KONSULTASI")) == (409, "INVALID_TRANSITION")


def test_ditunda_kembali_ke_status_semula(rs):
    dokter, petugas = rs.masuk("doctor"), rs.masuk("registration")
    e = rs.kunjungan(dokter)
    pindah(petugas, e, "MENUNGGU_TRIASE")
    assert pindah(petugas, e, "DITUNDA", "ke laboratorium").json()["held_from"] == "MENUNGGU_TRIASE"
    assert kode(pindah(petugas, e, "TERDAFTAR")) == (409, "INVALID_TRANSITION")
    assert pindah(petugas, e, "MENUNGGU_TRIASE").json()["held_from"] is None


def test_dokter_lain_mengambil_alih_dengan_alasan(rs):
    satu, dua = rs.masuk("doctor"), rs.masuk("doctor", nama="dr. Dua")
    e = rs.kunjungan(satu)
    pindah(satu, e, "MENUNGGU_DOKTER", "kontrol rutin")
    assert kode(pindah(dua, e, "KONSULTASI")) == (422, "REASON_REQUIRED")
    assert pindah(dua, e, "KONSULTASI", "dokter satu cuti").json()["doctor"]["full_name"] == "dr. Dua"


def test_nomor_antrean_unik_saat_serentak(rs):
    dokter = rs.masuk("doctor")
    with ThreadPoolExecutor(5) as ex:
        nomor = sorted(e["queue_no"] for e in ex.map(
            lambda i: rs.kunjungan(dokter, full_name=f"Pasien {'abcde'[i] * 5}"), range(5)))
    assert nomor == ["001", "002", "003", "004", "005"]
    gigi = rs.masuk("doctor", unit="unit_b")
    assert rs.kunjungan(gigi, unit="unit_b")["queue_no"] == "001"


def test_kunjungan_ganda_ditolak(rs):
    dokter, petugas = rs.masuk("doctor"), rs.masuk("registration")
    e = rs.kunjungan(dokter)
    isi = {"patient_id": e["patient"]["id"], "unit_id": str(rs.unit), "doctor_id": str(dokter.uid), "payer": "BPJS"}
    assert kode(petugas.post("encounters", json=isi)) == (409, "ENCOUNTER_EXISTS")
    assert kode(petugas.post("encounters", json={**isi, "doctor_id": str(petugas.uid)})) == (422, "NOT_A_DOCTOR")
    lampau = petugas.post("encounters", json={**isi, "occurred_at": "2026-01-05T23:30:00Z"}).json()
    assert lampau["occurred_at"].startswith("2026-01-05")       # dari formulir kertas saat gangguan
    [x] = rs.baca(select(Encounter.visit_date).where(Encounter.occurred_at.is_not(None)))
    assert str(x) == "2026-01-06"       # tanggal menurut zona waktu RS
    assert kode(petugas.post("encounters", json={**isi, "occurred_at": "2999-01-01T00:00:00Z"})) == (
        422, "INVALID_TIME")


def test_setiap_role_hanya_melihat_polinya(rs):
    umum, gigi = rs.masuk("doctor"), rs.masuk("doctor", unit="unit_b")
    e, g = rs.kunjungan(umum), rs.kunjungan(gigi, unit="unit_b", full_name="Siti")

    def daftar(c, **q):
        return [x["id"] for x in c.get("encounters", params=q).json()["items"]]
    assert daftar(umum) == [e["id"]] and daftar(gigi) == [g["id"]]
    assert daftar(rs.masuk("medical_records", unit=None)) == [e["id"], g["id"]]
    assert daftar(umum, unit_id=str(rs.unit_b)) == [] == daftar(umum, date="2020-01-01")
    assert gigi.get(f"encounters/{e['id']}").status_code == 403
    assert kode(rs.masuk("doctor", fac="fac2", unit="unit2").get(f"encounters/{e['id']}")) == (404, "NOT_FOUND")
    antrean = str(rs.masuk("registration").get("encounters").json())
    assert "triage" not in antrean and "chief_complaint" not in antrean


def test_persetujuan_tidak_bisa_ditimpa(rs):
    dokter, petugas = rs.masuk("doctor"), rs.masuk("registration")
    e = rs.kunjungan(dokter, consent="refused")
    assert e["status"] == "TERDAFTAR" and e["consent"] == "refused"     # penolakan tidak menghalangi pelayanan

    def setuju(status, versi="0", c=petugas):
        return c.post(f"encounters/{e['id']}/consents", json={
            "status": status, "given_by": "Istri", "relationship": "istri", "text_version": versi})
    assert kode(setuju("withdrawn")) == (409, "NO_ACTIVE_CONSENT")
    assert setuju("granted").json()["consent"] == "granted"
    rs.masuk("facility_admin").patch(f"facilities/{rs.fac}", json={"consent_text": "Teks baru yang lebih jelas."})
    assert kode(setuju("granted")) == (409, "CONSENT_TEXT_CHANGED")
    r = setuju("withdrawn", c=dokter).json()
    assert [x["status"] for x in r["consents"]] == ["refused", "granted", "withdrawn"] and r["consent"] == "withdrawn"
    assert "menolak" in rs.baca(select(Consent.text).where(Consent.status == "withdrawn"))[0]
    for perintah in ("UPDATE consents SET status = 'granted'", "DELETE FROM consents", "DELETE FROM encounter_events"):
        with pytest.raises(DBAPIError, match="permission denied"), tenant_session(rs.ctx, rs.pg) as s:
            s.execute(text(perintah))


def test_alergi_dari_triase(rs):
    dokter, perawat = rs.masuk("doctor"), rs.masuk("nurse")
    e = rs.kunjungan(dokter)
    jalur, pasien = f"encounters/{e['id']}/triage", f"patients/{e['patient']['id']}"
    assert kode(perawat.put(jalur, json={**TRIASE, "allergy_status": "present"})) == (422, "VALIDATION_ERROR")
    perawat.put(jalur, json={**TRIASE, "allergy_status": "present", "allergies": [{"substance": "Amoksisilin"}]})
    assert perawat.get(pasien).json()["allergy_status"] == "unknown"        # belum dikonfirmasi
    perawat.post(f"{jalur}/confirm")
    assert [a["substance"] for a in perawat.get(pasien).json()["allergies"]] == ["Amoksisilin"]
    r = perawat.put(jalur, json=TRIASE).json()
    assert r["triage"]["confirmed_at"] is None and r["status"] == "MENUNGGU_DOKTER"
    assert kode(perawat.post(f"{jalur}/confirm")) == (409, "ALLERGY_CONFLICT")


def test_triase_kosong_tidak_bisa_dikonfirmasi(rs):
    e, perawat = rs.kunjungan(rs.masuk("doctor")), rs.masuk("nurse")
    assert kode(perawat.post(f"encounters/{e['id']}/triage/confirm")) == (409, "TRIAGE_NOT_READY")
    perawat.put(f"encounters/{e['id']}/triage", json={})
    assert kode(perawat.post(f"encounters/{e['id']}/triage/confirm")) == (422, "TRIAGE_EMPTY")
    for salah in ({"vitals": {"systolic": {"value": -1}}}, {"vitals": {"ngawur": {"value": 1}}}):
        assert kode(perawat.put(f"encounters/{e['id']}/triage", json=salah)) == (422, "VALIDATION_ERROR")


def test_pasien_dengan_kunjungan_berjalan_tidak_bisa_digabung(rs):
    dokter = rs.masuk("doctor")
    a, b = rs.kunjungan(dokter), rs.kunjungan(dokter)
    r = rs.masuk("medical_records").post(f"patients/{a['patient']['id']}/merge", json={
        "into_id": b["patient"]["id"], "reason": "orang yang sama"})
    assert kode(r) == (409, "ENCOUNTER_OPEN")
