"""Setiap endpoint dicoba dengan data milik RS lain (Gate B-14).

Endpoint baru yang belum terdaftar di sini membuat uji ini gagal.
"""
import json
import re
from datetime import timedelta
from types import SimpleNamespace

import pytest
from conftest import RS
from sqlalchemy import select
from test_admin import endpoint
from test_encounters import TRIASE
from test_notes import obat, setujui, simpan
from test_recordings import ai, sampai_draf, siap, unggah  # noqa: F401

from medasst import worker
from medasst.db.models import ROLES, AiJob, AuditLog, Entitlement, SecurityAlert, UserRole
from medasst.db.session import tenant_session
from medasst.features import today

HARI = today("Asia/Jakarta")
KEMARIN = str(HARI - timedelta(1))
ORGANISASI = {"organization_admin", "auditor"}


@pytest.fixture
def korban(rs, ai):  # noqa: F811
    """RS dengan satu data nyata untuk tiap jenis yang bisa dituju lewat alamat."""
    dokter, admin = rs.masuk("doctor", nama="dr. Rahasia"), rs.masuk("facility_admin")
    rs.buka("docs.letters")
    e = siap(rs, dokter)
    rekaman, job = sampai_draf(rs, dokter, e)
    n = dokter.get(f"encounters/{e['id']}/notes").json()["items"][0]
    n = dokter.get(f"notes/{n['id']}").json()
    n["soap"]["plan"]["resep"] = [obat("Amoksisilin")]
    n = simpan(dokter, n)
    pasien = e["patient"]["id"]
    alergi = rs.masuk("nurse").post(f"patients/{pasien}/allergies", json={"substance": "Penisilin"}).json()
    r = dokter.post(f"notes/{n['id']}/validate")
    assert r.status_code == 200, (r.text, alergi)
    n = dokter.get(f"notes/{n['id']}").json()
    temuan = next(f["id"] for f in n["findings"] if f["blocking"])
    dokter.post(f"safety-findings/{temuan}/resolve", json={"note_id": n["id"], "reason": "sudah pernah minum, aman"})
    r = setujui(dokter, dokter.get(f"notes/{n['id']}").json())
    assert r.status_code == 200, r.text
    id_ = {
        "encounter_id": e["id"], "patient_id": pasien, "note_id": n["id"], "recording_id": rekaman["id"],
        "job_id": job["id"], "finding_id": temuan,
        "into_id": rs.kunjungan(dokter)["patient"]["id"], "facility_id": str(rs.fac), "unit_id": str(rs.unit),
        "user_id": str(dokter.uid), "allergy_id": (alergi.get("items") or [alergi])[0]["id"],
        "schedule_id": buat(admin, "schedules", unit_id=str(rs.unit), doctor_id=str(dokter.uid), weekday=1,
                            starts="08:00", ends="12:00"),
        "template_id": buat(admin, f"facilities/{rs.fac}/note-templates", name="Batuk", body="x"),
        "term_id": buat(admin, f"facilities/{rs.fac}/vocab-terms", term="Rahasiamab"),
        "report_id": buat(admin, "reports", facility_id=str(rs.fac), date_from=KEMARIN, date_to=KEMARIN),
        "document_id": buat(dokter, f"encounters/{e['id']}/documents", kind="sick_leave",
                            fields={"starts_on": KEMARIN, "days": 2}),
        "entitlement_id": str(rs.baca(select(Entitlement.id))[0]),
        "role_id": str(rs.baca(select(UserRole.id).where(UserRole.user_id == dokter.uid))[0]),
    }
    with tenant_session(rs.ctx, rs.owner) as s:
        a = SecurityAlert(organization_id=rs.org, facility_id=rs.fac, rule="denied", key=rs.org.hex, severity="SEV-3",
                          count=1)
        s.add(a)
        s.flush()
        id_["alert_id"] = str(a.id)
    return SimpleNamespace(rs=rs, dokter=dokter, admin=admin, id=id_, catatan=n)


def buat(c, alamat, **isi):
    r = c.post(alamat, json=isi)
    assert r.status_code == 201, (alamat, r.text)
    return r.json()["id"]


def isi_permintaan(k):
    """Isi yang sah, supaya penolakan berasal dari pemeriksaan kepemilikan dan bukan dari bentuk isian."""
    i = k.id
    alasan = {"reason": "alasan uji yang jelas"}
    rentang = {"date_from": KEMARIN, "date_to": KEMARIN}
    setuju = {"status": "granted", "given_by": "Budi", "relationship": "pasien", "text_version": "0"}
    peran = {"role": "doctor", "facility_id": i["facility_id"], "unit_id": i["unit_id"]}
    return {
        "POST /users": {**peran, "full_name": "Penyusup", "email": "penyusup@contoh.id"},
        "PATCH /users/{user_id}": {"full_name": "Diganti"}, "POST /users/{user_id}/roles": peran,
        "PATCH /facilities/{facility_id}": {"name": "Diganti"},
        "POST /units": {"facility_id": i["facility_id"], "name": "Poli Palsu"},
        "PATCH /units/{unit_id}": {"name": "Diganti"},
        "POST /schedules": {"unit_id": i["unit_id"], "doctor_id": i["user_id"], "weekday": 2, "starts": "08:00",
                            "ends": "09:00"},
        "POST /facilities/{facility_id}/note-templates": {"name": "Uji", "body": "isi"},
        "POST /facilities/{facility_id}/vocab-terms": {"term": "abc"},
        "POST /patients": {"full_name": "Pasien Palsu", "birth_date": "1980-01-01", "sex": "male",
                           "facility_id": i["facility_id"], "duplicate_confirmed": True},
        "PATCH /patients/{patient_id}": {"full_name": "Diganti"},
        "POST /patients/{patient_id}/allergies": {"substance": "Udang"},
        "PUT /patients/{patient_id}/allergy-status": {"status": "none"},
        "POST /patients/{patient_id}/allergies/{allergy_id}/void": alasan,
        "POST /patients/{patient_id}/merge": {**alasan, "into_id": i["into_id"]},
        "PATCH /units/{unit_id}/features": {"feature": "scribe.soap", "enabled": False},
        "POST /encounters": {"patient_id": i["patient_id"], "unit_id": i["unit_id"], "doctor_id": i["user_id"],
                             "payer": "Umum", "consent": setuju},
        "POST /encounters/{encounter_id}/transitions": {"to": "BATAL", **alasan},
        "POST /encounters/{encounter_id}/consents": {**setuju, "status": "withdrawn"},
        "PUT /encounters/{encounter_id}/triage": {**TRIASE},
        "PATCH /notes/{note_id}": {"version": k.catatan["version"], "soap": k.catatan["soap"]},
        "POST /safety-findings/{finding_id}/resolve": {**alasan, "note_id": i["note_id"]},
        "POST /notes/{note_id}/approve": {"version": k.catatan["version"], "password": "kuda biru melompat pagar"},
        "POST /notes/{note_id}/amend": alasan, "POST /notes/{note_id}/void": alasan,
        "POST /encounters/{encounter_id}/documents": {"kind": "prescription"},
        "POST /encounters/{encounter_id}/recordings": {"purpose": "consultation"},
        "POST /recordings/{recording_id}/complete": {"chunks": 1, "sha256": "0" * 64},
        "PATCH /recordings/{recording_id}/speakers": {"roles": {"S0": "pasien", "S1": "dokter"}},
        "POST /reports": {**rentang, "facility_id": i["facility_id"]},
        "PATCH /security-alerts/{alert_id}": {"status": "checking"},
    }


# Tidak menerima isi. Yang lain wajib ada di `isi_permintaan`.
TANPA_ISI = {"POST /users/{user_id}/invite", "POST /users/{user_id}/mfa/reset", "POST /encounters/{encounter_id}/notes",
             "POST /encounters/{encounter_id}/triage/confirm", "POST /notes/{note_id}/validate",
             "POST /notes/{note_id}/copied", "POST /documents/{document_id}/printed", "POST /ai/jobs/{job_id}/retry",
             "POST /ai/jobs/{job_id}/cancel", "PUT /recordings/{recording_id}/chunks/{index}"}
SARINGAN = {"/schedules": ("unit_id",), "/units": ("facility_id",), "/me/features": ("unit_id",),
            "/encounters": ("unit_id",), "/exports/records": ("facility_id",), "/security-alerts": ("facility_id",),
            "/patients": ("q",), "/audit-logs": ("actor_id",), "/audit-logs/export": ("actor_id",)}


def permintaan(k):
    """(nama, method, alamat, argumen, menuju data korban) untuk semua endpoint selain khusus admin aplikasi."""
    isi = isi_permintaan(k)
    belum = []
    for r in endpoint():
        jalur = r.path.removeprefix("/api/v1")
        if jalur.startswith("/admin/"):
            continue        # hanya admin aplikasi; penolakannya untuk semua role diuji di test_admin
        for method in r.methods:
            nama = f"{method} {jalur}"
            if method in ("POST", "PUT", "PATCH") and nama not in isi and nama not in TANPA_ISI:
                belum.append(nama)
            alamat = re.sub(r"\{(\w+)\}", lambda m: k.id.get(m[1], "0"), jalur).lstrip("/")
            arg = {"json": isi[nama]} if nama in isi else {"content": b"x"} if "/chunks/" in jalur else {}
            if method == "GET":
                arg["params"] = {x: k.id.get(x, "Budi") for x in SARINGAN.get(jalur, ())}
                arg["params"] |= {"actor_id": k.id["user_id"]} if "audit" in jalur else {}
                arg["params"] |= {"date_from": KEMARIN, "date_to": str(HARI)} if jalur == "/exports/records" else {}
            yield nama, method, alamat, arg, "{" in jalur or method != "GET"
    assert not belum, f"tambahkan isi permintaannya: {belum}"


def coba(k, penyusup):
    rahasia = [*k.id.values(), "dr. Rahasia", "Rahasiamab", str(k.rs.org)]
    masalah = []
    for nama, method, alamat, arg, menuju in permintaan(k):
        for role, c in penyusup.items():
            r = c.request(method, alamat, **arg)
            bocor = [x for x in rahasia if x in r.text]
            if bocor or r.status_code >= 500 or menuju and r.status_code not in (403, 404):
                masalah.append((nama, role, r.status_code, bocor, r.text[:200]))
    assert not masalah, "\n".join(map(str, masalah))


def potret(k):
    i = k.id
    out = [k.dokter.get(x).json() for x in (f"notes/{i['note_id']}", f"encounters/{i['encounter_id']}",
                                            f"patients/{i['patient_id']}", f"recordings/{i['recording_id']}",
                                            f"units?facility_id={i['facility_id']}")]
    return json.dumps([*out, k.admin.get("users").json(), k.admin.get(f"facilities/{i['facility_id']}").json()],
                      sort_keys=True)


def test_organisasi_lain(korban, pg, pg_owner, api):
    lain = RS(pg, pg_owner, api)
    for f in ("scribe.soap", "scribe.triage", "docs.letters"):
        lain.buka(f)
    awal = potret(korban)
    coba(korban, {role: lain.masuk(role) for role in ROLES})
    assert potret(korban) == awal


def test_fasilitas_lain_dalam_organisasi_yang_sama(korban):
    awal = potret(korban)
    coba(korban, {r: korban.rs.masuk(r, fac="fac2", unit="unit2") for r in ROLES if r not in ORGANISASI})
    assert potret(korban) == awal


def test_alamat_data_korban_memang_bisa_dibuka_pemiliknya(korban):
    """Tanpa ini, uji di atas bisa lulus karena alamatnya salah."""
    i = korban.id
    pemilik = (korban.dokter, korban.admin)
    for nama, method, alamat, arg, _ in permintaan(korban):
        if method == "GET" and "{" in nama and nama != "GET /recordings/{recording_id}/triage-draft":
            status = [c.get(alamat, **arg).status_code for c in pemilik]
            assert 200 in status, (nama, status)
    assert korban.rs.baca(select(AiJob.id).where(AiJob.id == i["job_id"]))


def test_admin_aplikasi_tidak_melihat_data_klinis(korban):
    dev = korban.rs.masuk(platform=True)
    klinis = ("/patients", "/encounters", "/notes", "/recordings", "/documents", "/ai/", "/exports", "/safety-findings")
    dicoba = 0
    for nama, method, alamat, arg, _ in permintaan(korban):
        if nama.split(" ")[1].startswith(klinis):
            assert dev.request(method, alamat, **arg).status_code == 403, nama
            dicoba += 1
    assert dicoba > 30
    for alamat in ("admin/usage", "admin/security", "admin/entitlements", "admin/facilities"):
        r = dev.get(alamat)
        assert r.status_code == 200 and "Budi" not in r.text and "dr. Rahasia" not in r.text, alamat


def test_penolakan_tercatat(korban, pg, pg_owner, api):
    lain = RS(pg, pg_owner, api)
    asing = lain.masuk("doctor")
    assert asing.get(f"notes/{korban.id['note_id']}").status_code == 404
    assert "denied" in {a.result for a in lain.baca(select(AuditLog).where(AuditLog.actor_id == asing.uid))}
    rekan = korban.rs.masuk("registration")
    assert rekan.get(f"notes/{korban.id['note_id']}").status_code == 403
    assert "denied" in {a.result for a in korban.rs.baca(select(AuditLog).where(AuditLog.actor_id == rekan.uid))}


def test_antrean_tetap_milik_organisasinya(korban, pg, pg_owner, api):
    """Worker mengerjakan rekaman RS lain tanpa mencampur hasilnya."""
    lain = RS(pg, pg_owner, api)
    dokter = lain.masuk("doctor")
    e = siap(lain, dokter)
    unggah(dokter, e)
    sampai_draf(lain, dokter, e)
    assert not worker.run_once()
    catatan = dokter.get(f"encounters/{e['id']}/notes").text
    assert korban.id["note_id"] not in catatan
