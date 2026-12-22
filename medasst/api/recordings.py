"""Rekaman, transkrip, peran pembicara, dan status pekerjaan AI (S-11, S-13, S-14)."""
from __future__ import annotations

import hashlib
from typing import Annotated, Literal
from uuid import UUID

from cryptography.exceptions import InvalidTag
from fastapi import APIRouter, Path, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from .. import audio, features
from ..auth.service import Principal
from ..db.models import AiJob, Encounter, Recording, Transcript, Unit
from .core import audit, permission, tx
from .encounters import JOB_SELESAI, REKAMAN, SELESAI, active_consent, cancel_jobs, get_encounter
from .errors import ApiError, not_found, request_info
from .notes import approved_of, draft_of

router = APIRouter(tags=["recordings"])
FITUR = {"triage": "scribe.triage", "consultation": "scribe.soap"}
MIME = {"audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/wav", "audio/x-wav", "audio/x-m4a", "audio/m4a",
        "audio/aac", "audio/flac", "audio/mp3"}
Peran = Literal["dokter", "pasien", "pendamping", "perawat", "lainnya", "SPEAKER_UNKNOWN"]


class RecordingIn(BaseModel):
    purpose: Literal["triage", "consultation"]
    mime: Annotated[str, Field(max_length=100)] = "audio/webm"


class CompleteIn(BaseModel):
    chunks: Annotated[int, Field(ge=1, le=audio.MAX_CHUNKS)]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class SpeakersIn(BaseModel):
    roles: dict[str, Peran]


def get_recording(s: Session, p: Principal, recording_id: UUID, *, lock: bool = False) -> tuple[Recording, Encounter]:
    q = select(Recording).where(Recording.id == recording_id)
    r = s.scalar(q.with_for_update() if lock else q)
    if not r:
        raise not_found("Rekaman")
    e = get_encounter(s, p, r.encounter_id, REKAMAN[r.purpose])
    return r, e


def _own(p: Principal, r: Recording, e: Encounter) -> None:
    if p.user_id not in (r.created_by, e.doctor_id):
        raise ApiError(403, "NOT_ATTENDING", "Rekaman ini dibuat petugas lain.")


def require_ai(s: Session, e: Encounter, purpose: str) -> None:
    """Hak fitur, persetujuan, dan keadaan kunjungan. Diperiksa saat mulai dan sekali lagi sebelum AI berjalan."""
    features.require(s, s.get(Unit, e.unit_id), FITUR[purpose])
    izin = active_consent(s, e.id)
    if not izin or izin.status != "granted":
        raise ApiError(409, "CONSENT_REQUIRED", "Pasien belum menyetujui perekaman. Lanjutkan dengan isian manual.",
                       fields={"manual": True})


def _view(r: Recording) -> dict:
    return {"id": r.id, "encounter_id": r.encounter_id, "purpose": r.purpose, "status": r.status,
            "received": list(audio.received(r.organization_id, r.id)) if r.status in ("CREATED", "UPLOADING") else []}


def job_view(j: AiJob) -> dict:
    return {"id": j.id, "encounter_id": j.encounter_id, "recording_id": j.recording_id, "status": j.status,
            "error_code": j.error_code, "retryable": j.retryable, "attempts": j.attempts}


@router.post("/encounters/{encounter_id}/recordings", status_code=201)
def create(encounter_id: UUID, body: RecordingIn, p: Principal = permission("recording.create")) -> dict:
    with tx(p) as s:
        e = get_encounter(s, p, encounter_id, "recording.create", lock=True)
        p.require(REKAMAN[body.purpose], e.facility_id, e.unit_id)
        if body.purpose == "consultation":
            if e.status not in ("KONSULTASI", "MENUNGGU_REVIEW"):
                raise ApiError(409, "NOT_IN_CONSULTATION", "Mulai konsultasinya dulu sebelum merekam.")
            if p.user_id != e.doctor_id:
                raise ApiError(403, "NOT_ATTENDING", "Hanya dokter yang menangani kunjungan ini yang bisa merekam.")
            n = draft_of(s, e.id)
            if (n and n.origin == "AI") or approved_of(s, e.id):
                raise ApiError(409, "NOTE_EXISTS", "Catatan dari rekaman sudah ada. Batalkan drafnya bila perlu ulang.")
        elif e.status in (*SELESAI, "KONSULTASI", "MENUNGGU_REVIEW"):
            raise ApiError(409, "TRIAGE_CLOSED", "Triase tidak bisa diubah setelah konsultasi dimulai.")
        require_ai(s, e, body.purpose)
        if s.scalar(select(AiJob.id).join(Recording, Recording.id == AiJob.recording_id).where(
                AiJob.encounter_id == e.id, Recording.purpose == body.purpose, AiJob.status.not_in(JOB_SELESAI))):
            raise ApiError(409, "JOB_ACTIVE", "Rekaman sebelumnya masih diproses.")
        mime = body.mime.split(";")[0].strip().lower()
        if mime not in MIME:
            raise ApiError(422, "UNSUPPORTED_AUDIO", "Jenis berkas ini belum didukung. Pakai webm, ogg, mp3, m4a, "
                                                     "wav, aac, atau flac.")
        r = Recording(organization_id=e.organization_id, facility_id=e.facility_id, encounter_id=e.id,
                      purpose=body.purpose, status="CREATED", mime=mime, created_by=p.user_id)
        s.add(r)
        s.flush()
        audit(s, p, "recording.create", "recording", r.id, facility_id=e.facility_id, unit_id=e.unit_id,
              detail={"purpose": r.purpose})
        return _view(r)


@router.get("/recordings/{recording_id}")
def read(recording_id: UUID, p: Principal = permission("recording.create")) -> dict:
    """`received` menyebut potongan yang sudah sampai, untuk melanjutkan unggahan yang terputus."""
    with tx(p) as s:
        r, _ = get_recording(s, p, recording_id)
        return _view(r)


def _save_chunk(p: Principal, recording_id: UUID, index: int, data: bytes) -> dict:
    with tx(p) as s:
        r, e = get_recording(s, p, recording_id, lock=True)
        _own(p, r, e)
        if r.status not in ("CREATED", "UPLOADING"):
            raise ApiError(409, "UPLOAD_CLOSED", "Unggahan rekaman ini sudah selesai.")
        ada = audio.received(r.organization_id, r.id)
        ada[index] = len(data)
        if sum(ada.values()) > audio.MAX_TOTAL:
            raise ApiError(413, "RECORDING_TOO_LARGE", "Rekaman terlalu besar.")
        audio.save(r.organization_id, r.id, index, data)
        r.status = "UPLOADING"
        return {**_view(r), "received": sorted(ada)}


@router.put("/recordings/{recording_id}/chunks/{index}")
async def upload_chunk(recording_id: UUID, index: Annotated[int, Path(ge=0, lt=audio.MAX_CHUNKS)], request: Request,
                       p: Principal = permission("recording.create")) -> dict:
    """Isi permintaan adalah byte potongan itu saja. Aman dikirim ulang."""
    data = bytearray()
    try:
        async for bagian in request.stream():       # berhenti begitu melewati batas, tanpa menampung semuanya
            data += bagian
            if len(data) > audio.MAX_CHUNK:
                raise ApiError(413, "CHUNK_TOO_LARGE", "Potongan rekaman terlalu besar.")
    except ClientDisconnect:        # halaman ditutup di tengah pengiriman: potongan ini dikirim ulang nanti
        raise ApiError(400, "UPLOAD_INTERRUPTED", "Pengiriman terputus.") from None
    if not data:
        raise ApiError(422, "EMPTY_CHUNK", "Potongan rekaman kosong.")
    return await run_in_threadpool(_save_chunk, p, recording_id, index, bytes(data))


@router.post("/recordings/{recording_id}/complete")
def complete(recording_id: UUID, body: CompleteIn, p: Principal = permission("recording.create")) -> dict:
    """Periksa keutuhan, lalu buat satu pekerjaan AI. Permintaan ulang mengembalikan pekerjaan yang sama."""
    with tx(p) as s:
        r, e = get_recording(s, p, recording_id, lock=True)
        _own(p, r, e)
        if ada := s.scalar(select(AiJob).where(AiJob.recording_id == r.id)):
            return job_view(ada)
        if r.status == "DELETED":
            raise ApiError(409, "UPLOAD_CLOSED", "Rekaman ini sudah dihapus.")
        potongan = audio.received(r.organization_id, r.id)
        if kurang := [i for i in range(body.chunks) if i not in potongan]:
            raise ApiError(409, "CHUNKS_MISSING", "Sebagian rekaman belum sampai.", fields={"missing": kurang})
        try:
            data = audio.load(r.organization_id, r.id, body.chunks)
        except InvalidTag:
            data = b""
        if hashlib.sha256(data).hexdigest() != body.sha256:
            raise ApiError(409, "CHECKSUM_MISMATCH", "Rekaman rusak di perjalanan. Kirim ulang.")
        require_ai(s, e, r.purpose)
        r.status, r.size, r.chunks, r.checksum, r.verified_at = (
            "VERIFIED", len(data), body.chunks, body.sha256, func.now())
        j = AiJob(organization_id=r.organization_id, facility_id=r.facility_id, unit_id=e.unit_id, encounter_id=e.id,
                  recording_id=r.id, next_at=func.now(), correlation_id=request_info().correlation_id)
        s.add(j)
        s.flush()
        s.refresh(j)
        audit(s, p, "recording.complete", "recording", r.id, facility_id=e.facility_id, unit_id=e.unit_id,
              detail={"size": r.size, "chunks": r.chunks})
        features.record(s, s.get(Unit, e.unit_id), FITUR[r.purpose], "recording", r.id, p=p)
        return job_view(j)


def _transcript(s: Session, r: Recording, *, lock: bool = False) -> Transcript:
    q = select(Transcript).where(Transcript.recording_id == r.id)
    t = s.scalar(q.with_for_update() if lock else q)
    if not t:
        raise ApiError(409, "TRANSCRIPT_NOT_READY", "Transkripnya belum selesai.")
    if t.purged_at:
        raise ApiError(410, "TRANSCRIPT_EXPIRED", "Transkrip ini sudah dihapus karena masa simpannya habis.")
    return t


@router.get("/recordings/{recording_id}/transcript")
def transcript(recording_id: UUID, p: Principal = permission("transcript.read")) -> dict:
    with tx(p) as s:
        r, e = get_recording(s, p, recording_id)
        t = _transcript(s, r)
        audit(s, p, "transcript.view", "recording", r.id, facility_id=e.facility_id, unit_id=e.unit_id)
        return {"segments": t.segments, "suggested_roles": t.suggested_roles, "confirmed_roles": t.confirmed_roles}


@router.patch("/recordings/{recording_id}/speakers")
def confirm_speakers(recording_id: UUID, body: SpeakersIn, p: Principal = permission("transcript.read")) -> dict:
    """Peran dari AI hanya usulan. SOAP baru dibuat setelah peran dikonfirmasi di sini (D-2)."""
    with tx(p) as s:
        r, e = get_recording(s, p, recording_id, lock=True)
        _own(p, r, e)
        t = _transcript(s, r, lock=True)
        j = s.scalar(select(AiJob).where(AiJob.recording_id == r.id).with_for_update())
        if j.status != "AWAITING_SPEAKERS":
            raise ApiError(409, "SPEAKERS_NOT_EXPECTED", "Peran pembicara sudah dikonfirmasi.")
        pembicara = {x["speaker"] for x in t.segments}
        if set(body.roles) != pembicara:
            raise ApiError(422, "SPEAKERS_INCOMPLETE", "Tentukan peran setiap pembicara.",
                           fields={"speakers": sorted(pembicara)})
        if "dokter" not in body.roles.values():
            raise ApiError(422, "NO_DOCTOR", "Tandai pembicara yang menjadi dokter.")
        t.confirmed_roles, t.confirmed_by, t.confirmed_at = body.roles, p.user_id, func.now()
        j.status, j.next_at, j.attempts, j.error_code = "DEIDENTIFYING", func.now(), 0, None
        s.flush()
        audit(s, p, "speakers.confirm", "recording", r.id, facility_id=e.facility_id, unit_id=e.unit_id)
        return job_view(j)


@router.get("/recordings/{recording_id}/triage-draft")
def triage_draft(recording_id: UUID, p: Principal = permission("triage.write")) -> dict:
    """Usulan isian. Belum tersimpan sebagai triase sebelum perawat menyimpannya."""
    with tx(p) as s:
        r, _ = get_recording(s, p, recording_id)
        t = _transcript(s, r)
        if not t.triage_draft:
            raise ApiError(409, "TRIAGE_DRAFT_NOT_READY", "Isian triase dari rekaman belum siap.")
        return {**t.triage_draft, "confirmed_at": None, "confirmed_by": None}


# ---------- pekerjaan AI ----------
def _job(s: Session, p: Principal, job_id: UUID, *, lock: bool = False) -> tuple[AiJob, Recording, Encounter]:
    j = s.get(AiJob, job_id)
    if not j:
        raise not_found("Pekerjaan")
    r, e = get_recording(s, p, j.recording_id, lock=lock)
    if lock:
        s.refresh(j, with_for_update=True)
    return j, r, e


@router.get("/ai/jobs/{job_id}")
def read_job(job_id: UUID, p: Principal = permission("transcript.read")) -> dict:
    with tx(p) as s:
        return job_view(_job(s, p, job_id)[0])


@router.post("/ai/jobs/{job_id}/retry")
def retry(job_id: UUID, p: Principal = permission("recording.create")) -> dict:
    with tx(p) as s:
        j, r, e = _job(s, p, job_id, lock=True)
        _own(p, r, e)
        if j.status != "FAILED" or not j.retryable:
            raise ApiError(409, "NOT_RETRYABLE", "Pekerjaan ini tidak bisa diulang.")
        if e.status in SELESAI:
            raise ApiError(409, "ENCOUNTER_CLOSED", "Kunjungan ini sudah selesai atau dibatalkan.")
        # Melanjutkan dari transkrip yang sudah ada, jadi rekaman tidak ditranskripsi dua kali.
        j.status, j.attempts, j.error_code, j.retryable, j.next_at, j.finished_at = (
            "QUEUED", 0, None, False, func.now(), None)
        s.flush()
        audit(s, p, "job.retry", "ai_job", j.id, facility_id=e.facility_id, unit_id=e.unit_id)
        return job_view(j)


@router.post("/ai/jobs/{job_id}/cancel")
def cancel(job_id: UUID, p: Principal = permission("recording.create")) -> dict:
    with tx(p) as s:
        j, r, e = _job(s, p, job_id, lock=True)
        _own(p, r, e)
        if j.status in JOB_SELESAI:
            raise ApiError(409, "JOB_FINISHED", "Pekerjaan ini sudah berhenti.")
        cancel_jobs(s, e.id, "CANCELLED_BY_USER")
        s.flush()
        audit(s, p, "job.cancel", "ai_job", j.id, facility_id=e.facility_id, unit_id=e.unit_id)
        return job_view(j)
