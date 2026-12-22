"""Pasien: enkripsi, pencarian, duplikat, alergi, dan pemisahan antarfasilitas."""
from concurrent.futures import ThreadPoolExecutor

from conftest import RS, kode
from sqlalchemy import select

from medasst.api.patients import name_key
from medasst.db.models import AuditLog, Patient

NIK = "3171234567890001"
BUDI = {"full_name": "Tn. Budi Santoso", "birth_date": "1980-05-01", "sex": "male", "nik": NIK, "phone": "0812345678",
        "address": "Jl. Melati 5"}


def daftar(c, **isi):
    return c.post("patients", json={**BUDI, **isi})


def test_data_sensitif_terenkripsi(rs):
    c = rs.masuk("registration")
    r = daftar(c)
    assert r.status_code == 201
    x = r.json()
    assert (x["mrn"], x["nik_masked"], x["phone"], x["address"]) == (
        "000001", "************0001", "0812345678", "Jl. Melati 5")
    assert x["allergy_status"] is None      # pendaftaran tidak berhak melihat alergi
    [p] = rs.baca(select(Patient))
    for rahasia, kolom in ((NIK, p.nik), (NIK, p.nik_index), ("0812345678", p.phone), ("Melati", p.address)):
        assert rahasia not in kolom
    assert not any(v in str([a.detail for a in rs.baca(select(AuditLog))]) for v in ("Budi", NIK))


def test_isi_mengikuti_role(rs):
    x = daftar(rs.masuk("registration")).json()
    dokter = rs.masuk("doctor").get(f"patients/{x['id']}").json()
    assert dokter["allergy_status"] == "unknown" and dokter["phone"] == "0812345678"
    kasir = rs.masuk("billing").get(f"patients/{x['id']}").json()
    assert (kasir["full_name"], kasir["phone"], kasir["nik_masked"], kasir["allergy_status"]) == (
        "Tn. Budi Santoso", None, None, None)
    assert daftar(rs.masuk("doctor")).status_code == 403
    assert rs.masuk("facility_admin").get(f"patients/{x['id']}").status_code == 403


def test_pencarian(rs):
    c = rs.masuk("registration")
    a = daftar(c).json()
    b = daftar(c, full_name="Budiman", birth_date="1990-01-01", nik=None, mrn="RS-77").json()

    def cari(q, **isi):
        return [x["id"] for x in c.get("patients", params={"q": q, **isi}).json()["items"]]
    assert cari("budi") == [a["id"], b["id"]]
    assert cari("BUDI sant") == cari(NIK) == cari("3171 2345 6789 0001") == cari("01-05-1980") == cari(
        "1980-05-01") == cari("0000") == [a["id"]]
    assert cari("rs-7") == [b["id"]]
    assert cari("") == cari("b") == cari("%%") == cari("123") == []
    satu = c.get("patients", params={"q": "budi", "limit": 1}).json()
    assert cari("budi", limit=1, cursor=satu["next_cursor"]) == [b["id"]]


def test_duplikat(rs):
    c = rs.masuk("registration")
    a = daftar(c, nik=None).json()
    r = daftar(c, full_name="Budi Santosa", nik=None)
    assert kode(r) == (409, "POSSIBLE_DUPLICATE")
    assert [x["id"] for x in r.json()["error"]["fields"]["candidates"]] == [a["id"]]
    b = daftar(c, full_name="Budi Santosa", duplicate_confirmed=True)
    assert b.status_code == 201 and b.json()["mrn"] == "000002"
    r = daftar(c, full_name="Orang Lain", birth_date="1999-09-09", duplicate_confirmed=True)
    assert kode(r) == (409, "DUPLICATE_NIK")        # NIK sama tidak bisa dilewati
    assert daftar(c, full_name="Siti Aminah", sex="female", nik=None).status_code == 201


def test_pendaftaran_serentak_tidak_ganda(rs):
    c = [rs.masuk("registration") for _ in range(4)]
    with ThreadPoolExecutor(4) as ex:
        hasil = [r.status_code for r in ex.map(lambda x: daftar(x, nik=None), c)]
    assert sorted(hasil) == [201, 409, 409, 409]


def test_isian_tidak_wajar(rs):
    c = rs.masuk("registration")
    for isi in ({"nik": "123"}, {"birth_date": "2999-01-01"}, {"sex": "x"}, {"full_name": "a"}):
        r = daftar(c, **isi)
        assert kode(r) == (422, "VALIDATION_ERROR") and list(r.json()["error"]["fields"]) == list(isi)


def test_alergi_membedakan_tidak_ada_dan_belum_diketahui(rs):
    x = daftar(rs.masuk("registration")).json()
    c = rs.masuk("nurse")
    jalur = f"patients/{x['id']}"
    assert c.get(jalur).json()["allergy_status"] == "unknown"
    assert c.put(f"{jalur}/allergy-status", json={"status": "none"}).json()["allergy_status"] == "none"
    a = c.post(f"{jalur}/allergies", json={"substance": "Amoksisilin", "reaction": "ruam"}).json()
    assert a["recorded_by"] == "Tes nurse"
    assert c.get(jalur).json()["allergy_status"] == "present"
    assert kode(c.post(f"{jalur}/allergies", json={"substance": "amoksisilin"})) == (409, "ALREADY_EXISTS")
    assert kode(c.put(f"{jalur}/allergy-status", json={"status": "none"})) == (409, "ALLERGY_RECORDED")
    b = c.post(f"{jalur}/allergies/{a['id']}/void", json={"reason": "salah pasien"}).json()
    assert (b["allergy_status"], b["allergies"]) == ("unknown", [])


def test_fasilitas_lain_tidak_melihat_pasien(rs, pg, pg_owner, api):
    x = daftar(rs.masuk("registration")).json()
    lain = RS(pg, pg_owner, api)
    for c in (rs.masuk("registration", fac="fac2", unit="unit2"), lain.masuk("registration")):
        assert kode(c.get(f"patients/{x['id']}")) == (404, "NOT_FOUND")
        assert kode(c.patch(f"patients/{x['id']}", json={"phone": "1"})) == (404, "NOT_FOUND")
        assert c.get("patients", params={"q": "budi"}).json()["items"] == []
        assert daftar(c).status_code == 201         # NIK yang sama boleh ada di fasilitas lain
        assert daftar(c, facility_id=str(rs.fac)).status_code == 404


def test_penggabungan(rs):
    c, rm, perawat = rs.masuk("registration"), rs.masuk("medical_records"), rs.masuk("nurse")
    a = daftar(c).json()
    b = daftar(c, full_name="Budi S", nik=None, duplicate_confirmed=True).json()
    perawat.post(f"patients/{b['id']}/allergies", json={"substance": "Aspirin"})
    isi = {"into_id": a["id"], "reason": "orang yang sama"}
    assert c.post(f"patients/{b['id']}/merge", json=isi).status_code == 403
    g = rm.post(f"patients/{b['id']}/merge", json=isi).json()
    assert g["id"] == a["id"] and [x["substance"] for x in g["allergies"]] == ["Aspirin"]
    assert rm.get(f"patients/{b['id']}").json()["merged_into_id"] == a["id"]
    assert [x["id"] for x in c.get("patients", params={"q": "budi"}).json()["items"]] == [a["id"]]
    assert kode(c.patch(f"patients/{b['id']}", json={"phone": "1"})) == (409, "PATIENT_MERGED")
    d = daftar(c, full_name="Orang Lain", nik="3171234567890002").json()
    assert kode(rm.post(f"patients/{d['id']}/merge", json=isi)) == (409, "NIK_MISMATCH")


def test_kunci_nama():
    assert name_key("Ny. Siti  Nurhaliza") == "siti nurhaliza"
    assert name_key("H.") == "h"
