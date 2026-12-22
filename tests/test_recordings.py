"""Rekaman, antrean AI, konfirmasi peran, dan masa simpan. Penyedia AI diganti tiruan; tidak ada panggilan keluar."""
import hashlib
from datetime import timedelta
from uuid import uuid4

import pytest
from conftest import kode
from sqlalchemy import func, select, text, update
from test_encounters import TRIASE, pindah
from test_notes import KOSONG_AI, konsultasi, setujui, simpan, tulis

from medasst import audio, worker
from medasst.config import settings
from medasst.db.models import AiCall, AiJob, AuditLog, Note, Recording, Transcript, Unit, UsageEvent
from medasst.db.session import tenant_session
from medasst.providers import CallRecord, ProviderError

SUARA = [b"potongan-satu", b"potongan-dua"]
SEGMEN = [
    {"id": "seg-1", "speaker": "S0", "text": "Selamat pagi Pak Budi, apa keluhannya?", "start_ms": 0, "end_ms": 900},
    {"id": "seg-2", "speaker": "S1", "text": "Batuk sudah tiga hari, Dok.", "start_ms": 900, "end_ms": 2000},
    {"id": "seg-3", "speaker": "S0", "text": "Ini infeksi saluran napas.", "start_ms": 2000, "end_ms": 3000}]


def draf():
    s = KOSONG_AI()
    dari = {"source_type": "TRANSCRIPT_SEGMENT", "perlu_konfirmasi": False}
    s["subjective"]["keluhan_utama"] = {"label": "Keluhan utama", "nilai": "Batuk 3 hari", "source_id": "seg-2",
                                        "bukti": "Batuk sudah tiga hari", **dari}
    s["assessment"]["diagnosis"] = [{"nama": "ISPA", "jenis": "kerja", "diucapkan_dokter": True, "icd10_kode": "J06.9",
                                     "icd10_nama": "", "source_id": "seg-3", "bukti": "infeksi saluran napas", **dari}]
    return s


class Tiruan:
    def __init__(self):
        self.galat, self.dikirim, self.saat_soap = {}, [], None

    def _jawab(self, tugas, isi, masukan=None):
        self.dikirim.append((tugas, masukan))
        c = CallRecord(tugas, "tiruan", "m-1", cost_usd=0.01, input_tokens=10, output_tokens=5, duration_ms=1200)
        if kode_ := self.galat.get(tugas):
            c.status = kode_
            raise ProviderError(kode_, "gagal", c)
        return isi, c

    def transcribe(self, data, mime, nama):
        return self._jawab("stt", SEGMEN, data)

    def suggest_roles(self, teks, speakers):
        return self._jawab("peran", {"S0": "dokter", "S1": "pasien"}, teks)

    def generate_soap(self, teks, triase):
        if self.saat_soap:
            self.saat_soap()
        return self._jawab("soap", draf(), (teks, triase))

    def extract_triase(self, teks):
        k = {"source_type": "TRANSCRIPT_SEGMENT", "source_id": "seg-2", "perlu_konfirmasi": False}
        kosong = dict.fromkeys(("nadi", "suhu", "laju_napas", "saturasi_o2", "berat_badan", "tinggi_badan",
                                "gula_darah", "skala_nyeri"))
        return self._jawab("triase", {
            **kosong, "tekanan_darah": {"label": "Tekanan darah", "nilai": "120/80 mmHg", "bukti": "karangan", **k},
            "suhu": {"label": "Suhu", "nilai": "38,4 °C", "bukti": "tiga hari", **k},
            "keluhan_utama": {"label": "Keluhan utama", "nilai": "Batuk", "bukti": "Batuk sudah tiga hari", **k},
            "keluhan_lain": [], "catatan_perawat": [], "bagian_tidak_jelas": [],
            "alergi": [{"label": "Alergi", "nilai": "tidak ada", "bukti": "tiga hari", **k}]}, teks)


@pytest.fixture
def ai(monkeypatch, tmp_path, pg_owner):
    t = Tiruan()
    monkeypatch.setattr(settings, "audio_dir", tmp_path)
    monkeypatch.setattr(worker.stt, "transcribe", t.transcribe)
    for nama in ("suggest_roles", "generate_soap", "extract_triase"):
        monkeypatch.setattr(worker.llm, nama, getattr(t, nama))
    with pg_owner.begin() as c:     # sisa antrean uji lain tidak ikut dikerjakan
        c.execute(text("ALTER TABLE ai_jobs NO FORCE ROW LEVEL SECURITY"))
        c.execute(text("UPDATE ai_jobs SET next_at = NULL"))
        c.execute(text("ALTER TABLE ai_jobs FORCE ROW LEVEL SECURITY"))
    return t


def unggah(c, e, purpose="consultation", potongan=SUARA):
    r = c.post(f"encounters/{e['id']}/recordings", json={"purpose": purpose, "mime": "audio/webm;codecs=opus"})
    assert r.status_code == 201, r.text
    r = r.json()
    for i, isi in enumerate(potongan):
        assert c.put(f"recordings/{r['id']}/chunks/{i}", content=isi).status_code == 200
    return r


def selesai(c, r, potongan=SUARA):
    return c.post(f"recordings/{r['id']}/complete", json={
        "chunks": len(potongan), "sha256": hashlib.sha256(b"".join(potongan)).hexdigest()})


def siap(rs, dokter):
    rs.buka()
    return konsultasi(rs, dokter)


def sampai_draf(rs, dokter, e):
    """Kembalikan (rekaman, pekerjaan) setelah SOAP jadi."""
    r = unggah(dokter, e)
    j = selesai(dokter, r).json()
    assert worker.run_once()
    dokter.patch(f"recordings/{r['id']}/speakers", json={"roles": {"S0": "dokter", "S1": "pasien"}})
    assert worker.run_once()
    return r, dokter.get(f"ai/jobs/{j['id']}").json()


def ubah(rs, model, id_, **nilai):
    with tenant_session(rs.ctx, rs.owner) as s:
        s.execute(update(model).where(model.id == id_).values(**nilai))


def test_dari_rekaman_sampai_catatan_disetujui(rs, ai):
    dokter = rs.masuk("doctor")
    e = siap(rs, dokter)
    r = unggah(dokter, e)
    j = selesai(dokter, r).json()
    assert j["status"] == "QUEUED" and selesai(dokter, r).json()["id"] == j["id"]        # satu rekaman, satu pekerjaan
    assert worker.run_once() and not worker.run_once()
    k = dokter.get(f"encounters/{e['id']}").json()
    assert (k["ai_status"], k["job_id"], k["recording_id"], k["note_id"]) == (
        "AWAITING_SPEAKERS", j["id"], r["id"], None)
    t = dokter.get(f"recordings/{r['id']}/transcript").json()
    assert t["suggested_roles"] == {"S0": "dokter", "S1": "pasien"} and t["confirmed_roles"] is None
    url = f"recordings/{r['id']}/speakers"
    assert kode(dokter.patch(url, json={"roles": {"S0": "dokter"}})) == (422, "SPEAKERS_INCOMPLETE")
    assert kode(dokter.patch(url, json={"roles": {"S0": "pasien", "S1": "pasien"}})) == (422, "NO_DOCTOR")
    assert "soap" not in dict(ai.dikirim)
    assert dokter.patch(url, json={"roles": {"S0": "dokter", "S1": "pasien"}}).json()["status"] == "DEIDENTIFYING"
    assert worker.run_once()
    k = dokter.get(f"encounters/{e['id']}").json()
    assert k["ai_status"] == "READY_FOR_REVIEW"
    n = dokter.get(f"notes/{k['note_id']}").json()
    assert n["origin"] == "AI" and n["findings"] == []
    assert n["soap"]["subjective"]["keluhan_utama"]["waktu"] == "00:00"
    # Nama pasien tidak pernah ikut terkirim, dan audio yang diproses utuh.
    kirim = dict(ai.dikirim)
    assert kirim["stt"] == b"".join(SUARA) and "Budi" not in str(kirim["soap"]) + kirim["peran"]
    assert "120/80" in str(kirim["soap"][1])
    n["soap"]["subjective"]["keluhan_utama"]["nilai"] = "Batuk kering 3 hari"
    n = simpan(dokter, n)
    assert n["soap"]["subjective"]["keluhan_utama"]["source_type"] == "MANUAL"
    assert n["soap"]["assessment"]["diagnosis"][0]["bukti_valid"] is True
    assert setujui(dokter, n).json()["status"] == "APPROVED"
    assert {u.stage for u in rs.baca(select(UsageEvent).where(UsageEvent.feature == "scribe.soap"))} == {
        "consent", "recording", "transcript", "draft", "reviewed", "approved"}
    assert sorted(c.task for c in rs.baca(select(AiCall))) == ["peran", "soap", "stt"]


def test_unggahan_terputus_dan_rusak(rs, ai):
    dokter = rs.masuk("doctor")
    r = unggah(dokter, siap(rs, dokter), potongan=SUARA[:1])
    assert dokter.get(f"recordings/{r['id']}").json()["received"] == [0]
    x = selesai(dokter, r)
    assert kode(x) == (409, "CHUNKS_MISSING") and x.json()["error"]["fields"]["missing"] == [1]
    dokter.put(f"recordings/{r['id']}/chunks/1", content=b"rusak")
    assert kode(selesai(dokter, r)) == (409, "CHECKSUM_MISMATCH")
    dokter.put(f"recordings/{r['id']}/chunks/1", content=SUARA[1])
    assert selesai(dokter, r).status_code == 200
    assert kode(dokter.put(f"recordings/{r['id']}/chunks/1", content=b"x")) == (409, "UPLOAD_CLOSED")


def test_batas_ukuran_dan_jenis_berkas(rs, ai, monkeypatch):
    dokter = rs.masuk("doctor")
    e = siap(rs, dokter)
    assert kode(dokter.post(f"encounters/{e['id']}/recordings", json={"purpose": "consultation", "mime": "text/html"})
                ) == (422, "UNSUPPORTED_AUDIO")
    r = unggah(dokter, e)
    monkeypatch.setattr(audio, "MAX_CHUNK", 20)
    assert kode(dokter.put(f"recordings/{r['id']}/chunks/2", content=b"x" * 21)) == (413, "CHUNK_TOO_LARGE")
    monkeypatch.setattr(audio, "MAX_TOTAL", 30)
    assert kode(dokter.put(f"recordings/{r['id']}/chunks/2", content=b"x" * 19)) == (413, "RECORDING_TOO_LARGE")


def test_rekaman_tersimpan_terenkripsi(rs, ai):
    dokter = rs.masuk("doctor")
    r = unggah(dokter, siap(rs, dokter))
    berkas = [f for f in settings.audio_dir.rglob("*") if f.is_file()]
    assert len(berkas) == 2 and not any(SUARA[0] in f.read_bytes() for f in berkas)
    assert audio.load(rs.org, r["id"], 2) == b"".join(SUARA)
    berkas[0].replace(berkas[1])        # potongan yang tertukar tempat tidak bisa dibuka
    assert kode(selesai(dokter, r))[0] == 409


def test_siapa_dan_kapan_boleh_merekam(rs, ai):
    dokter, perawat = rs.masuk("doctor"), rs.masuk("nurse")
    e = konsultasi(rs, dokter)
    url, isi = f"encounters/{e['id']}/recordings", {"purpose": "consultation"}
    assert kode(dokter.post(url, json=isi)) == (403, "FEATURE_NOT_ENTITLED")
    rs.buka()
    assert kode(rs.masuk("doctor").post(url, json=isi)) == (403, "NOT_ATTENDING")
    assert perawat.post(url, json=isi).status_code == 403
    r = unggah(dokter, e)
    assert perawat.get(f"recordings/{r['id']}").status_code == 403       # rekaman konsultasi bukan untuk perawat
    assert rs.masuk("doctor", fac="fac2", unit="unit2").get(f"recordings/{r['id']}").status_code == 404
    tolak = rs.kunjungan(dokter, consent="refused")
    pindah(dokter, tolak, "MENUNGGU_DOKTER", "kontrol rutin")
    pindah(dokter, tolak, "KONSULTASI")
    assert kode(dokter.post(f"encounters/{tolak['id']}/recordings", json=isi)) == (409, "CONSENT_REQUIRED")


def test_persetujuan_dicabut_menghentikan_ai(rs, ai):
    dokter = rs.masuk("doctor")
    e = siap(rs, dokter)
    j = selesai(dokter, unggah(dokter, e)).json()
    cabut = {"status": "withdrawn", "given_by": "Budi", "relationship": "pasien", "text_version": "0"}
    assert dokter.post(f"encounters/{e['id']}/consents", json=cabut).status_code == 200
    assert not worker.run_once() and ai.dikirim == []
    r = dokter.get(f"ai/jobs/{j['id']}").json()
    assert (r["status"], r["error_code"]) == ("CANCELLED", "CONSENT_WITHDRAWN")


def test_dicabut_saat_ai_sedang_menulis_hasilnya_dibuang(rs, ai):
    dokter = rs.masuk("doctor")
    e = siap(rs, dokter)
    cabut = {"status": "withdrawn", "given_by": "Budi", "relationship": "pasien", "text_version": "0"}
    ai.saat_soap = lambda: dokter.post(f"encounters/{e['id']}/consents", json=cabut)
    _, j = sampai_draf(rs, dokter, e)
    assert j["status"] == "CANCELLED" and rs.baca(select(Note)) == []


def test_hak_dicabut_sebelum_ai_berjalan(rs, ai):
    dokter = rs.masuk("doctor")
    hak = rs.buka()
    e = konsultasi(rs, dokter)
    j = selesai(dokter, unggah(dokter, e)).json()
    rs.masuk(platform=True).patch(f"admin/entitlements/{hak}", json={"revoked": True, "reason": "kontrak berakhir"})
    assert worker.run_once() and ai.dikirim == []
    assert dokter.get(f"ai/jobs/{j['id']}").json()["error_code"] == "FEATURE_NOT_ENTITLED"
    assert tulis(dokter, e)["origin"] == "MANUAL"       # jalur manual tetap ada


def test_kuota_terakhir_tetap_diselesaikan(rs, ai):
    dokter = rs.masuk("doctor")
    rs.buka(quota=1)
    e = konsultasi(rs, dokter)
    assert sampai_draf(rs, dokter, e)[1]["status"] == "READY_FOR_REVIEW"
    lain = konsultasi(rs, dokter)
    assert kode(dokter.post(f"encounters/{lain['id']}/recordings", json={"purpose": "consultation"})) == (
        403, "QUOTA_EXCEEDED")


def test_gangguan_sementara_dicoba_lagi_lalu_gagal(rs, ai):
    dokter = rs.masuk("doctor")
    r = unggah(dokter, siap(rs, dokter))
    j = selesai(dokter, r).json()
    ai.galat["stt"] = "TIMEOUT"
    for _ in range(worker.MAX_PERCOBAAN):
        assert worker.run_once() and not worker.run_once()      # menunggu jeda
        ubah(rs, AiJob, j["id"], next_at=func.now() - timedelta(seconds=1)) if len(ai.dikirim) < 3 else None
    x = dokter.get(f"ai/jobs/{j['id']}").json()
    assert (x["status"], x["error_code"], x["retryable"]) == ("FAILED", "TIMEOUT", True)
    assert len(rs.baca(select(AiCall))) == 3
    assert [u.error_code for u in rs.baca(select(UsageEvent).where(UsageEvent.stage == "failed"))] == ["TIMEOUT"]
    ai.galat.clear()
    assert dokter.post(f"ai/jobs/{j['id']}/retry").json()["status"] == "QUEUED"
    assert worker.run_once()
    assert dokter.get(f"ai/jobs/{j['id']}").json()["status"] == "AWAITING_SPEAKERS"


def test_gagal_permanen_dan_lanjut_dari_transkrip(rs, ai):
    dokter = rs.masuk("doctor")
    e = siap(rs, dokter)
    ai.galat["soap"] = "AUTH"
    _, j = sampai_draf(rs, dokter, e)
    assert (j["status"], j["error_code"]) == ("FAILED", "AUTH")
    ai.galat.clear()
    dokter.post(f"ai/jobs/{j['id']}/retry")
    assert worker.run_once()
    assert dokter.get(f"ai/jobs/{j['id']}").json()["status"] == "READY_FOR_REVIEW"
    assert [t for t, _ in ai.dikirim].count("stt") == 1         # tidak ditranskripsi dua kali
    assert kode(dokter.post(f"ai/jobs/{j['id']}/retry")) == (409, "NOT_RETRYABLE")


def test_rekaman_tanpa_ucapan_tidak_diulang(rs, ai):
    dokter = rs.masuk("doctor")
    j = selesai(dokter, unggah(dokter, siap(rs, dokter))).json()
    ai.galat["stt"] = "EMPTY_TRANSCRIPT"
    worker.run_once()
    x = dokter.get(f"ai/jobs/{j['id']}").json()
    assert (x["status"], x["retryable"]) == ("FAILED", False)


def test_worker_mati_pekerjaan_dilanjutkan_worker_lain(rs, ai):
    dokter = rs.masuk("doctor")
    j = selesai(dokter, unggah(dokter, siap(rs, dokter))).json()
    mati = worker.claim()
    assert str(mati.id) == j["id"] and worker.claim() is None       # sewa masih berlaku
    ubah(rs, AiJob, j["id"], next_at=func.now() - timedelta(seconds=1))
    assert worker.run_once()
    assert dokter.get(f"ai/jobs/{j['id']}").json()["status"] == "AWAITING_SPEAKERS"
    with pytest.raises(worker.Lost):
        worker._process(mati)                                       # worker lama hidup lagi: tidak bisa menulis
    assert len(rs.baca(select(Transcript))) == 1


def test_draf_ai_tidak_menimpa_tulisan_dokter(rs, ai):
    dokter = rs.masuk("doctor")
    e = siap(rs, dokter)
    n = tulis(dokter, e)
    sampai_draf(rs, dokter, e)
    [ada] = rs.baca(select(Note))
    assert str(ada.id) == n["id"] and ada.version == n["version"]
    n = dokter.get(f"notes/{n['id']}").json()
    assert n["soap"]["assessment"]["diagnosis"][0]["source_type"] == "MANUAL"
    # Isian dari saran AI boleh diambil dan tetap membawa buktinya.
    n["soap"]["subjective"]["keluhan_utama"] = n["ai_suggestion"]["subjective"]["keluhan_utama"]
    n = simpan(dokter, n)
    assert n["soap"]["subjective"]["keluhan_utama"]["bukti_valid"] is True


def test_triase_dari_suara(rs, ai):
    dokter, perawat = rs.masuk("doctor"), rs.masuk("nurse")
    rs.buka("scribe.triage")
    e = rs.kunjungan(dokter)
    r = unggah(perawat, e, "triage")
    j = selesai(perawat, r).json()
    assert kode(perawat.get(f"recordings/{r['id']}/triage-draft")) == (409, "TRANSCRIPT_NOT_READY")
    assert worker.run_once()
    assert perawat.get(f"ai/jobs/{j['id']}").json()["status"] == "READY_FOR_REVIEW"
    d = perawat.get(f"recordings/{r['id']}/triage-draft").json()
    assert d["vitals"]["systolic"] == {"value": 120.0, "source": "AI", "quote": "karangan", "needs_confirmation": True}
    assert d["vitals"]["temperature"]["value"] == 38.4 and not d["vitals"]["temperature"]["needs_confirmation"]
    assert d["allergy_status"] == "none" and d["confirmed_at"] is None
    k = perawat.get(f"encounters/{e['id']}").json()
    assert k["triage"] is None and k["job_id"] == j["id"]       # belum tersimpan sebagai triase
    assert dokter.get(f"encounters/{e['id']}").json()["job_id"] is None
    simpan_ = {k: v for k, v in d.items() if not k.startswith("confirmed")}
    assert perawat.put(f"encounters/{e['id']}/triage", json=simpan_).status_code == 200


def test_masa_simpan(rs, ai):
    dokter = rs.masuk("doctor")
    e = siap(rs, dokter)
    r, _ = sampai_draf(rs, dokter, e)
    n = dokter.get(f"notes/{rs.baca(select(Note.id))[0]}").json()
    n = setujui(dokter, n).json()
    worker.purge()
    assert audio.received(rs.org, r["id"])          # belum tujuh hari
    with rs.owner.begin() as c:
        c.execute(text("ALTER TABLE notes DISABLE TRIGGER kunci_catatan"))
    ubah(rs, Note, n["id"], approved_at=func.now() - timedelta(days=8))
    with rs.owner.begin() as c:
        c.execute(text("ALTER TABLE notes ENABLE TRIGGER kunci_catatan"))
    worker.purge()
    assert not audio.received(rs.org, r["id"]) and rs.baca(select(Recording))[0].status == "DELETED"
    assert rs.baca(select(Transcript))[0].segments
    ubah(rs, Transcript, rs.baca(select(Transcript.id))[0], created_at=func.now() - timedelta(days=91))
    worker.purge()
    assert kode(dokter.get(f"recordings/{r['id']}/transcript")) == (410, "TRANSCRIPT_EXPIRED")
    assert {"recording.purge", "transcript.purge"} <= {a.action for a in rs.baca(select(AuditLog))}
    # Koreksi setelah transkrip dihapus tetap bisa diperiksa terhadap kutipan yang tersimpan.
    b = dokter.post(f"notes/{n['id']}/amend", json={"reason": "salah ketik"}).json()
    assert not any(f["rule"] == "SAF-001" for f in b["findings"]) and setujui(dokter, b).status_code == 200


def test_rekaman_yang_tidak_selesai_dihapus_setelah_30_hari(rs, ai):
    dokter = rs.masuk("doctor")
    r = unggah(dokter, siap(rs, dokter))
    ubah(rs, Recording, r["id"], created_at=func.now() - timedelta(days=31))
    worker.purge()
    assert dokter.get(f"recordings/{r['id']}").json()["status"] == "DELETED"
    assert kode(selesai(dokter, r)) == (409, "UPLOAD_CLOSED")


def test_mode_demo_hanya_untuk_organisasi_contoh(rs, ai, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", "true")
    dokter = rs.masuk("doctor")
    j = selesai(dokter, unggah(dokter, siap(rs, dokter))).json()
    worker.run_once()
    assert dokter.get(f"ai/jobs/{j['id']}").json()["error_code"] == "DEMO_NOT_ALLOWED"
    assert rs.baca(select(Transcript)) == []


def test_pemberitahuan_paket_sekali_per_ambang(rs, monkeypatch):
    terkirim = []
    monkeypatch.setattr(settings, "smtp_host", "smtp.contoh.id")
    monkeypatch.setattr(worker.mailer, "send_expiring", lambda *a: terkirim.append(a))
    admin = rs.masuk("facility_admin")
    rs.buka(hari=6)
    rs.buka("docs.letters", hari=60)
    worker.notify_expiring()
    worker.notify_expiring()
    milik = [t for t in terkirim if t[0] == f"{admin.uid.hex}@contoh.id"]
    assert [(t[1], t[3]) for t in milik] == [("SOAP otomatis", 6)]
    rs.buka(hari=200)           # sudah diperpanjang: tidak diingatkan lagi
    terkirim.clear()
    ubah(rs, Unit, rs.unit, name="Poli Umum")
    worker.notify_expiring()
    assert not [t for t in terkirim if t[0] == f"{admin.uid.hex}@contoh.id"]


def test_pekerjaan_tidak_bocor_antar_organisasi(rs, ai):
    dokter = rs.masuk("doctor")
    j = selesai(dokter, unggah(dokter, siap(rs, dokter))).json()
    assert kode(rs.masuk("doctor", unit="unit_b").get(f"ai/jobs/{j['id']}"))[0] == 403
    assert dokter.get(f"ai/jobs/{uuid4()}").status_code == 404
    assert dokter.post(f"ai/jobs/{j['id']}/cancel").json()["status"] == "CANCELLED"
    k = dokter.get(f"encounters/{j['encounter_id']}").json()
    assert (k["job_id"], k["recording_id"], k["ai_status"]) == (None, None, None)
    assert unggah(dokter, k)            # boleh merekam ulang


def test_triase_saat_konsultasi_ditolak(rs, ai):
    dokter, perawat = rs.masuk("doctor"), rs.masuk("nurse")
    rs.buka("scribe.triage")
    e = konsultasi(rs, dokter, TRIASE)
    assert kode(perawat.post(f"encounters/{e['id']}/recordings", json={"purpose": "triage"})) == (409, "TRIAGE_CLOSED")
