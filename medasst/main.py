"""Server FastAPI (berjalan lokal di komputer klinik).

Tidak ada yang disimpan otomatis: audio dan draf hanya diproses di memori. Data baru ditulis
ke folder rekam_medis/ ketika dokter menekan "Setujui & simpan"."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import llm, stt, validators
from .config import ROOT, settings
from .deid import Deidentifier
from .export import to_markdown

STATIC = Path(__file__).resolve().parent / "static"
RECORDS = ROOT / "rekam_medis"
app = FastAPI(title="Medasst — AI Medical Scribe (prototipe)")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
def status():
    return {
        "stt_provider": "demo" if settings.demo_stt else settings.stt_provider,
        "llm": "demo" if settings.demo_llm else {"main": settings.model_main, "fast": settings.model_fast},
        "demo_stt": settings.demo_stt,
        "demo_llm": settings.demo_llm,
    }


async def _segments(audio: UploadFile | None, text: str, kind: str):
    if text.strip():
        return stt.parse_text_transcript(text), "teks"
    if audio is None:
        if settings.demo_stt:
            return stt.demo_transcript(kind), "demo"
        raise HTTPException(400, "Kirim rekaman audio atau tempel transkrip.")
    data = await audio.read()
    if not data and not settings.demo_stt:
        raise HTTPException(400, "File audio kosong.")
    try:
        return stt.transcribe(data, audio.content_type or "", audio.filename or "", kind)
    except stt.STTError as e:
        raise HTTPException(502, str(e))


def _deid(identity_json: str) -> Deidentifier:
    try:
        identity = json.loads(identity_json or "{}")
    except json.JSONDecodeError:
        identity = {}
    return Deidentifier(identity=identity)


@app.post("/api/triase")
async def triase(audio: UploadFile | None = File(None), text: str = Form(""), identity: str = Form("{}")):
    segs, source = await _segments(audio, text, "triase")
    transcript = stt.to_text(segs)
    d = _deid(identity)
    safe = d.deidentify(transcript)
    try:
        result = llm.extract_triase(safe)
    except llm.LLMError as e:
        raise HTTPException(502, str(e))
    return {"source": source, "segments": segs, "sent_to_llm": safe, "triase": d.reidentify(result)}


@app.post("/api/transcribe")
async def transcribe(audio: UploadFile | None = File(None), text: str = Form(""), identity: str = Form("{}")):
    segs, source = await _segments(audio, text, "konsultasi")
    speakers = list(dict.fromkeys(s["speaker"] for s in segs))
    d = _deid(identity)
    try:
        roles = llm.guess_roles(d.deidentify(stt.to_text(segs)), speakers)
    except llm.LLMError:
        roles = {}
    return {"source": source, "segments": segs, "speakers": speakers, "roles": roles}


class SoapRequest(BaseModel):
    segments: list[dict]
    roles: dict[str, str] = {}
    triase: dict | None = None
    identity: dict = {}


@app.post("/api/soap")
def soap(req: SoapRequest):
    """Tahap 3-5: samarkan identitas -> Claude menyusun draf -> cek otomatis.
    Draf dikembalikan dalam keadaan TERSAMAR; identitas baru dipasang saat disetujui."""
    d = Deidentifier(identity=req.identity)
    transcript = d.deidentify(stt.to_text(req.segments, req.roles))
    triase = None
    if req.triase:  # data triase juga disamarkan sebelum dikirim
        triase = json.loads(d.deidentify(json.dumps(req.triase, ensure_ascii=False)))
    try:
        note = llm.generate_soap(transcript, triase)
    except llm.LLMError as e:
        raise HTTPException(502, str(e))
    segs_deid = [{**sg, "text": d.deidentify(sg.get("text", ""))} for sg in req.segments]
    return {"sent_to_llm": transcript, "soap": note, "mapping": d.mapping, "segments_deid": segs_deid,
            "checks": validators.check(note, req.triase), "status": "draf"}


class CheckRequest(BaseModel):
    soap: dict
    triase: dict | None = None


@app.post("/api/check")
def recheck(req: CheckRequest):
    return {"checks": validators.check(req.soap, req.triase)}


class ApproveRequest(BaseModel):
    soap: dict
    mapping: dict[str, str] = {}
    identity: dict = {}
    triase: dict | None = None
    segments: list[dict] = []
    dokter: str = ""
    disetujui: bool = False
    riwayat_perubahan: list[dict] = []


@app.post("/api/approve")
def approve(req: ApproveRequest):
    """Tahap 6: hanya di sini data disimpan, dan hanya bila dokter menyetujui."""
    if not req.disetujui or not req.dokter.strip():
        raise HTTPException(400, "Isi nama dokter dan centang persetujuan sebelum menyimpan.")
    d = Deidentifier(identity=req.identity, mapping=dict(req.mapping))
    final = d.reidentify(req.soap)
    md = to_markdown(final, req.identity, req.dokter)
    now = datetime.now()
    rid = re.sub(r"[^A-Za-z0-9_-]", "", str(req.identity.get("no_rm") or "tanpaRM")) or "tanpaRM"
    base = RECORDS / f"{now:%Y%m%d_%H%M%S}_{rid}"
    RECORDS.mkdir(exist_ok=True)
    record = {"status": "disetujui", "disetujui_oleh": req.dokter, "waktu_persetujuan": now.isoformat(),
              "identitas": req.identity, "triase": req.triase, "soap": final,
              "cek_otomatis_terakhir": validators.check(final, req.triase),
              "riwayat_perubahan": req.riwayat_perubahan, "transkrip": req.segments}
    base.with_suffix(".json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    base.with_suffix(".md").write_text(md, encoding="utf-8")
    return {"status": "disetujui", "file": str(base.with_suffix(".json").name), "markdown": md, "soap": final}
