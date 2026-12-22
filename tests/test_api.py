import json

import pytest

from medasst import main, stt
from medasst.providers import CallRecord

ROLES = {"S0": "dokter", "S1": "pasien"}
AUDIO = {"audio": ("a.webm", b"bukan audio contoh", "audio/webm")}


def soap_body(segments, **kw):
    return {"segments": segments, "roles": ROLES, "peran_dikonfirmasi": True, **kw}


# ---------- A-02: data contoh tidak boleh muncul diam-diam ----------
def test_tanpa_kunci_menjadi_galat_bukan_data_contoh(client):
    segs = stt.parse_text_transcript("S0: kaki terkilir?\nS1: iya")
    for r in (client.post("/api/transcribe", files=AUDIO), client.post("/api/triase", files=AUDIO),
              client.post("/api/soap", json=soap_body(segs))):
        assert r.status_code == 503 and r.json()["code"] == "NO_API_KEY"


def test_mode_auto_lama_tidak_mengaktifkan_demo(client, monkeypatch):
    monkeypatch.setattr(main.settings, "demo_mode", "auto")
    assert client.get("/api/status").json()["demo"] is False


def test_demo_menolak_masukan_asli(client, demo):
    assert client.post("/api/transcribe", files=AUDIO).status_code == 400
    assert client.post("/api/triase", data={"text": "S0: tensi 120/80"}).status_code == 400
    segs = stt.parse_text_transcript("S0: kaki terkilir?\nS1: iya")
    assert client.post("/api/soap", json=soap_body(segs)).status_code == 400


# ---------- A-04: peran ----------
def test_peran_hanya_usulan_dan_wajib_dikonfirmasi(client, demo):
    t = client.post("/api/transcribe").json()
    assert t["usulan_peran"] == ROLES and "roles" not in t
    body = soap_body(t["segments"])
    assert client.post("/api/soap", json={**body, "peran_dikonfirmasi": False}).status_code == 409
    assert client.post("/api/soap", json={**body, "roles": {"S1": "pasien"}}).status_code == 409
    assert client.post("/api/soap", json={**body, "roles": {"S0": "direktur"}}).status_code == 422
    assert client.post("/api/soap", json=body).status_code == 200


def test_usulan_gagal_tidak_menghalangi_transkrip(client):
    r = client.post("/api/transcribe", data={"text": "S0: halo\nS1: ya"})
    assert r.status_code == 200 and r.json()["usulan_peran"] == {}
    assert r.json()["panggilan_ai"][0]["status"] == "NO_API_KEY"


# ---------- Alur utuh ----------
@pytest.fixture
def draft(client, demo):
    triase = client.post("/api/triase").json()["triase"]
    segs = client.post("/api/transcribe").json()["segments"]
    return triase, segs, client.post("/api/soap", json=soap_body(segs, triase=triase)).json()


def approve(client, draft, **kw):
    triase, segs, res = draft
    return client.post("/api/approve", json={
        "soap": res["soap"], "mapping": res["mapping"], "triase": triase, "segments": segs,
        "identity": {"nama": "Siti", "no_rm": "RM-1"}, "dokter": "dr. A", "disetujui": True,
        "panggilan_ai": res["panggilan_ai"], **kw})


def test_alur_demo_sampai_tersimpan_dan_ditandai_contoh(client, draft):
    assert not [c for c in draft[2]["checks"] if c.get("memblokir")]
    r = approve(client, draft)
    assert r.status_code == 200 and "DATA CONTOH" in r.json()["markdown"]
    saved = json.loads((main.RECORDS / r.json()["file"]).read_text(encoding="utf-8"))
    assert saved["mode_demo"] is True and saved["panggilan_ai"][0]["task"] == "soap"


def test_server_menahan_persetujuan_isian_tanpa_bukti(client, draft):
    dx = draft[2]["soap"]["assessment"]["diagnosis"][0]
    dx.update(bukti="ini infeksi bakteri", bukti_valid=True)     # klaim browser tidak dipercaya
    assert approve(client, draft).status_code == 409
    dx["source_type"] = "MANUAL"
    assert approve(client, draft).status_code == 200


def test_identitas_tidak_dikirim_ke_ai_dan_kembali_saat_disetujui(client, monkeypatch):
    seen = {}

    def fake(transcript, triase):
        seen.update(transcript=transcript, triase=triase)
        it = {"label": "Keluhan", "nilai": "[PASIEN] demam", "bukti": "[PASIEN] demam", "perlu_konfirmasi": False,
              "source_type": "TRANSCRIPT_SEGMENT", "source_id": "seg-2"}
        return {"subjective": {"keluhan_utama": it}}, CallRecord("soap", "uji", "uji")
    monkeypatch.setattr(main.llm, "generate_soap", fake)
    segs = stt.parse_text_transcript("[00:01] S0: keluhannya?\n[00:03] S1: Siti Rahayu demam")
    identity = {"nama": "Siti Rahayu"}
    triase = {"keluhan_utama": {"label": "K", "nilai": "Siti demam"}}
    res = client.post("/api/soap", json=soap_body(segs, identity=identity, triase=triase)).json()
    assert "Siti" not in json.dumps(seen)
    assert res["soap"]["subjective"]["keluhan_utama"]["bukti_valid"] is True
    r = approve(client, (triase, segs, res), identity=identity)
    assert r.status_code == 200, r.text
    assert "Siti Rahayu demam" in r.json()["markdown"]
