"""Server FastAPI (berjalan lokal di komputer klinik).

Tidak ada yang disimpan otomatis: audio dan draf hanya diproses di memori. Data baru ditulis
ke folder rekam_medis/ ketika dokter menekan "Setujui & simpan"."""
from __future__ import annotations

import json
import logging
import re
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from starlette.concurrency import run_in_threadpool

from . import evidence, llm, stt, validators, worker
from .api import errors as api_errors
from .api.routes import router as api_router
from .auth.routes import router as auth_router
from .config import ROOT, settings
from .db.session import get_engine
from .deid import Deidentifier
from .export import to_markdown
from .providers import CallRecord, ProviderError


class _NoQuery(logging.Filter):
    """Pencarian pasien memuat nama di alamat permintaan. Log akses hanya boleh berisi jalurnya."""
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) >= 3:
            record.args = (*record.args[:2], str(record.args[2]).split("?")[0], *record.args[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(_NoQuery())
STATIC = Path(__file__).resolve().parent / "static"
RECORDS = ROOT / "rekam_medis"


@asynccontextmanager
async def lifespan(_: FastAPI):
    with worker.running():
        yield


app = FastAPI(title="Medasst — AI Medical Scribe (prototipe)", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
api_errors.install(app)
app.include_router(auth_router)
app.include_router(api_router)


@app.middleware("http")
async def request_context(request: Request, call_next):
    info = api_errors.RequestInfo(ip=request.client.host if request.client else "",
                                  user_agent=request.headers.get("user-agent", ""))
    api_errors.REQUEST.set(info)
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = str(info.correlation_id)
    if request.url.path == "/static/app/klinik.html" or request.url.path.startswith(api_errors.PREFIX):
        response.headers.update({
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
            "Content-Security-Policy":
                "default-src 'self'; img-src 'self' data:; media-src 'self' blob:; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
    return response


@app.get("/api/v1/health")
def health():
    """Untuk pemantauan: tidak memuat apa pun selain hidup atau tidaknya server dan database."""
    siap = False
    if settings.database_url:
        try:
            with get_engine().connect() as c:
                siap = c.scalar(text("SELECT 1")) == 1
        except OperationalError:
            return JSONResponse({"status": "degraded", "database": False}, 503)
    return {"status": "ok", "database": siap}


@app.get("/masuk")
def login_page():
    # Bagian #token=... pada tautan undangan dibawa browser sendiri ke alamat tujuan.
    return RedirectResponse("/static/app/klinik.html", 302)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.exception_handler(ProviderError)
def provider_error(_: Request, e: ProviderError):
    status = 503 if e.code == "NO_API_KEY" else 502
    return JSONResponse(status_code=status, content={
        "detail": str(e), "code": e.code, "panggilan_ai": [e.call.as_dict()] if e.call else []})


@app.get("/api/status")
def status():
    stt_key = settings.openai_key if settings.stt_provider == "openai" else settings.deepgram_key
    return {
        "demo": settings.demo,
        "stt_provider": "demo" if settings.demo else settings.stt_provider,
        "stt_ready": settings.demo or bool(stt_key),
        "llm": {"main": settings.model_main, "fast": settings.model_fast},
        "llm_ready": settings.demo or bool(settings.anthropic_key),
    }


async def _segments(audio: UploadFile | None, text: str, kind: str) -> tuple[list[dict], str, list[CallRecord]]:
    if settings.demo:
        # Hasil demo selalu sama. Menerima masukan asli di sini akan membuat hasil contoh tampak seperti hasil asli.
        if text.strip() or audio is not None:
            raise HTTPException(400, "Mode demo hanya memakai data contoh. Kosongkan rekaman dan transkrip, "
                                     "atau set DEMO_MODE=false untuk memproses masukan sendiri.")
        return stt.demo_transcript(kind), "demo", []
    if text.strip():
        return stt.parse_text_transcript(text), "teks", []
    data = await audio.read() if audio is not None else b""
    if not data:
        raise HTTPException(400, "Kirim rekaman audio atau tempel transkrip.")
    segs, call = await run_in_threadpool(stt.transcribe, data, audio.content_type or "", audio.filename or "")
    return segs, call.provider, [call]


def _deid(identity_json: str) -> Deidentifier:
    try:
        identity = json.loads(identity_json or "{}")
    except json.JSONDecodeError:
        raise HTTPException(400, "Data identitas tidak terbaca. Muat ulang halaman.") from None
    return Deidentifier(identity=identity)


def _calls(calls: list[CallRecord]) -> list[dict]:
    return [c.as_dict() for c in calls]


@app.post("/api/triase")
async def triase(audio: UploadFile | None = File(None), text: str = Form(""), identity: str = Form("{}")):
    d = _deid(identity)
    segs, source, calls = await _segments(audio, text, "triase")
    segs_deid = d.deidentify_segments(segs)
    safe = stt.to_text(segs_deid)
    result, call = await run_in_threadpool(llm.extract_triase, safe)
    evidence.attach(result, segs_deid)
    for _, item in evidence.iter_items(result):
        if item["bukti_valid"] is False:
            item["perlu_konfirmasi"] = True
    return {"source": source, "segments": segs, "sent_to_llm": safe, "triase": d.reidentify(result),
            "panggilan_ai": _calls([*calls, call])}


@app.post("/api/transcribe")
async def transcribe(audio: UploadFile | None = File(None), text: str = Form(""), identity: str = Form("{}")):
    """Transkrip dan USULAN peran. Usulan baru berlaku setelah pengguna mengonfirmasi (MTS 6.7, D-2)."""
    d = _deid(identity)
    segs, source, calls = await _segments(audio, text, "konsultasi")
    speakers = list(dict.fromkeys(s["speaker"] for s in segs))
    try:
        usulan, call = await run_in_threadpool(
            llm.suggest_roles, stt.to_text(d.deidentify_segments(segs)), speakers)
        calls.append(call)
    except ProviderError as e:  # usulan hanya bantuan: tanpa usulan pun pengguna bisa memilih sendiri
        usulan = {}
        if e.call:
            calls.append(e.call)
    return {"source": source, "segments": segs, "speakers": speakers, "usulan_peran": usulan,
            "panggilan_ai": _calls(calls)}


class Segment(BaseModel):
    id: str
    speaker: str
    text: str
    start_ms: int | None = None
    end_ms: int | None = None


Peran = Literal["dokter", "pasien", "pendamping", "perawat", "lainnya", "SPEAKER_UNKNOWN"]


class SoapRequest(BaseModel):
    segments: list[Segment]
    roles: dict[str, Peran] = {}
    peran_dikonfirmasi: bool = False
    triase: dict | None = None
    identity: dict = {}


@app.post("/api/soap")
def soap(req: SoapRequest):
    """Tahap 3-5: samarkan identitas -> Claude menyusun draf -> cek otomatis.
    Draf dikembalikan dalam keadaan TERSAMAR; identitas baru dipasang saat disetujui."""
    segments = [s.model_dump() for s in req.segments]
    if not any(s["text"].strip() for s in segments):
        raise HTTPException(400, "Transkrip kosong.")
    if not req.peran_dikonfirmasi:
        raise HTTPException(409, "Konfirmasi dulu peran setiap pembicara sebelum membuat SOAP.")
    if "dokter" not in {req.roles.get(s["speaker"]) for s in segments}:
        raise HTTPException(409, "Tandai pembicara yang menjadi dokter sebelum membuat SOAP.")
    if settings.demo and segments != stt.demo_transcript("konsultasi"):
        raise HTTPException(400, "Mode demo hanya bisa membuat SOAP dari transkrip contoh.")
    d = Deidentifier(identity=req.identity)
    segs_deid = d.deidentify_segments(segments)
    transcript = stt.to_text(segs_deid, req.roles)
    triase = d.deidentify_values(req.triase) if req.triase else None
    note, call = llm.generate_soap(transcript, triase)
    evidence.attach(note, segs_deid, triase)
    return {"sent_to_llm": transcript, "soap": note, "mapping": d.mapping, "segments_deid": segs_deid,
            "checks": validators.check(note, req.triase), "status": "draf", "panggilan_ai": _calls([call])}


class CheckRequest(BaseModel):
    soap: dict
    triase: dict | None = None
    segments: list[Segment] = []     # segmen tersamar, sama dengan yang dibaca AI


@app.post("/api/check")
def recheck(req: CheckRequest):
    evidence.attach(req.soap, [s.model_dump() for s in req.segments], req.triase)
    return {"checks": validators.check(req.soap, req.triase)}


class ApproveRequest(BaseModel):
    soap: dict
    mapping: dict[str, str] = {}
    identity: dict = {}
    triase: dict | None = None
    segments: list[Segment] = []
    dokter: str = ""
    disetujui: bool = False
    riwayat_perubahan: list[dict] = []
    panggilan_ai: list[dict] = []


@app.post("/api/approve")
def approve(req: ApproveRequest):
    """Tahap 6: hanya di sini data disimpan, dan hanya bila dokter menyetujui."""
    if not req.disetujui or not req.dokter.strip():
        raise HTTPException(400, "Isi nama dokter dan centang persetujuan sebelum menyimpan.")
    d = Deidentifier(identity=req.identity, mapping=dict(req.mapping))
    segments = [s.model_dump() for s in req.segments]
    evidence.attach(req.soap, d.deidentify_segments(segments), d.deidentify_values(req.triase))
    checks = validators.check(req.soap, req.triase)
    blockers = [c for c in checks if c.get("memblokir")]
    if blockers:
        raise HTTPException(409, "Belum bisa disetujui. " + " ".join(c["pesan"] for c in blockers))
    final = d.reidentify(req.soap)
    md = to_markdown(final, req.identity, req.dokter, settings.demo)
    now = datetime.now()
    rid = re.sub(r"[^A-Za-z0-9_-]", "", str(req.identity.get("no_rm") or "tanpaRM")) or "tanpaRM"
    base = RECORDS / f"{now:%Y%m%d_%H%M%S}_{rid}"
    RECORDS.mkdir(exist_ok=True)
    record = {"status": "disetujui", "mode_demo": settings.demo, "disetujui_oleh": req.dokter,
              "waktu_persetujuan": now.isoformat(), "identitas": req.identity, "triase": req.triase, "soap": final,
              "cek_otomatis_terakhir": checks, "riwayat_perubahan": req.riwayat_perubahan,
              "panggilan_ai": req.panggilan_ai, "transkrip": segments}
    base.with_suffix(".json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    base.with_suffix(".md").write_text(md, encoding="utf-8")
    return {"status": "disetujui", "file": str(base.with_suffix(".json").name), "markdown": md, "soap": final}
