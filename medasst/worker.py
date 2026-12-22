"""Pekerja latar: antrean AI di PostgreSQL, penghapusan rekaman yang habis masa simpannya, dan pemberitahuan paket.

Pekerjaan diambil dengan SKIP LOCKED dan sewa berbatas waktu. Bila worker mati, sewanya habis dan pekerjaan
dilanjutkan dari tahap terakhir yang tersimpan. Setiap penulisan memeriksa sewa itu, jadi worker yang terlambat atau
pekerjaan yang sudah dibatalkan tidak pernah menulis hasil.
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from . import audio, crypto, evidence, features, llm, security, soap, stt
from .api.encounters import JOB_SELESAI
from .api.errors import ApiError
from .api.notes import approved_of, confirmed_triage, draft_of, save_revision
from .api.recordings import FITUR, require_ai
from .auth import mailer
from .config import settings
from .db.models import (
    AiCall,
    AiJob,
    AuditLog,
    Encounter,
    Entitlement,
    EntitlementNotice,
    Facility,
    Note,
    Patient,
    Recording,
    Report,
    Transcript,
    Unit,
    User,
    UserRole,
)
from .db.session import TenantContext, set_local, tenant_session
from .db.siapkan import ORG_CONTOH
from .deid import Deidentifier
from .providers import CallRecord, ProviderError

log = logging.getLogger("medasst.worker")
SEWA = timedelta(minutes=15)        # lebih lama dari batas waktu satu panggilan penyedia
MAX_PERCOBAAN = 3
SEMENTARA = {"TIMEOUT", "CONNECTION", "RATE_LIMIT", "API_ERROR", "INVALID_OUTPUT"}      # layak dicoba lagi otomatis
PERCUMA = {"EMPTY_TRANSCRIPT", "AUDIO_DELETED", "DEMO_NOT_ALLOWED"}                     # diulang pun hasilnya sama
AUDIO_MAKS = timedelta(days=30)     # D-6
AMBANG = (1, 7, 14, 30)
NIHIL = UUID(int=0)


class Lost(Exception):
    """Pekerjaan sudah dibatalkan atau diambil worker lain."""


@dataclass(frozen=True)
class Job:
    id: UUID
    org: UUID
    fac: UUID
    unit: UUID
    encounter: UUID
    recording: UUID
    lease: UUID
    attempts: int

    @property
    def ctx(self) -> TenantContext:
        return TenantContext(self.org, self.fac, (self.fac,))


@contextmanager
def _platform() -> Iterator[Session]:
    """Hanya membuka tabel tanpa isi klinis."""
    with tenant_session(TenantContext(NIHIL)) as s:
        set_local(s, platform="on")
        yield s


def claim() -> Job | None:
    with _platform() as s:
        j = s.scalar(select(AiJob).where(AiJob.next_at <= func.now()).order_by(AiJob.next_at).limit(1)
                     .with_for_update(skip_locked=True))
        if not j:
            return None
        j.attempts += 1
        j.lease, j.next_at = uuid4(), func.now() + SEWA
        s.flush()
        return Job(j.id, j.organization_id, j.facility_id, j.unit_id, j.encounter_id, j.recording_id, j.lease,
                   j.attempts)


def _set(s: Session, job: Job, status: str | None = None, **nilai) -> None:
    """Ubah pekerjaan hanya bila sewanya masih milik worker ini."""
    if status:
        nilai["status"] = status
    r = s.execute(update(AiJob).where(AiJob.id == job.id, AiJob.lease == job.lease)
                  .values({"next_at": func.now() + SEWA, **nilai}))
    if not r.rowcount:
        raise Lost


def _stop(s: Session, job: Job, status: str, **nilai) -> None:
    _set(s, job, status, **{"next_at": None, "lease": None, "finished_at": func.now(), **nilai})


def _stage(job: Job, status: str) -> None:
    with tenant_session(job.ctx) as s:
        _set(s, job, status)


def _call(s: Session, job: Job, c: CallRecord | None) -> None:
    if c:
        s.add(AiCall(organization_id=job.org, facility_id=job.fac, unit_id=job.unit, job_id=job.id, task=c.task,
                     provider=c.provider, model=c.model_used or c.model_requested, prompt_version=c.prompt_version,
                     status=c.status, duration_ms=c.duration_ms, audio_seconds=c.audio_seconds,
                     input_tokens=c.input_tokens, output_tokens=c.output_tokens, cost_usd=c.cost_usd))


def run_once() -> bool:
    """Kerjakan satu pekerjaan. False bila antrean kosong."""
    job = claim()
    if not job:
        return False
    try:
        if job.attempts > MAX_PERCOBAAN:
            raise ProviderError("WORKER_LOST", "Pekerjaan berulang kali terputus.")
        _process(job)
    except Lost:
        log.info("Pekerjaan %s dilepas", job.id)
    except ProviderError as e:
        _fail(job, e.code, e.call)
    except Exception as e:      # noqa: BLE001  satu pekerjaan rusak tidak boleh menghentikan antrean
        log.error("Pekerjaan %s gagal: %s", job.id, type(e).__name__)    # tanpa pesan: bisa memuat isi klinis
        _fail(job, "UNEXPECTED", None)
    return True


def _fail(job: Job, code: str, call: CallRecord | None) -> None:
    try:
        with tenant_session(job.ctx) as s:
            _call(s, job, call)
            if code in SEMENTARA and job.attempts < MAX_PERCOBAAN:
                _set(s, job, error_code=code, lease=None,
                     next_at=func.now() + timedelta(seconds=30 * 4 ** (job.attempts - 1)))
                return
            _stop(s, job, "FAILED", error_code=code, retryable=code not in PERCUMA, failed_stage=AiJob.status)
            r = s.get(Recording, job.recording)
            features.record(s, s.get(Unit, job.unit), FITUR[r.purpose], "failed", job.id, result="error",
                            error_code=code)
    except Lost:
        pass


def _check(job: Job, purpose: str) -> bool:
    """Persetujuan yang dicabut, kunjungan yang batal, atau hak yang dicabut menghentikan AI sebelum data dikirim."""
    with tenant_session(job.ctx) as s:
        e = s.get(Encounter, job.encounter)
        code = "ENCOUNTER_CANCELLED" if e.status == "BATAL" else None
        if not code:
            try:
                require_ai(s, e, purpose)
            except ApiError as err:
                # Kuota dihitung saat merekam. Rekaman yang memakai jatah terakhir tetap diselesaikan.
                code = None if err.code == "QUOTA_EXCEEDED" else err.code
        if code:
            _stop(s, job, "CANCELLED", error_code=code)
    return not code


def _deid(s: Session, e: Encounter) -> Deidentifier:
    x = s.get(Patient, e.patient_id)

    def buka(k):
        return crypto.decrypt(getattr(x, k), x.organization_id, k)
    return Deidentifier(identity={"nama": x.full_name, "no_rm": x.mrn, "nik": buka("nik"), "telepon": buka("phone"),
                                  "alamat": buka("address"), "tgl_lahir": x.birth_date.isoformat()})


def _process(job: Job) -> None:
    if settings.demo and job.org != ORG_CONTOH:
        raise ProviderError("DEMO_NOT_ALLOWED", "Hasil contoh hanya untuk Organisasi Contoh.")
    with tenant_session(job.ctx) as s:
        r = s.get(Recording, job.recording)
        t = s.scalar(select(Transcript).where(Transcript.recording_id == r.id))
        s.expunge_all()
    if not _check(job, r.purpose):
        return
    if t and t.purged_at:
        raise ProviderError("AUDIO_DELETED", "Transkripnya sudah dihapus.")
    if not t:
        segments = _transcribe(job, r)
        if not _check(job, r.purpose):
            return
    else:
        segments = t.segments
    if r.purpose == "triage":
        _triage(job, segments)
    elif t and t.confirmed_roles:
        _soap(job, segments, t.confirmed_roles)
    else:
        _suggest(job, segments)


def _transcribe(job: Job, r: Recording) -> list[dict]:
    _stage(job, "TRANSCRIBING")
    if settings.demo:
        segments = stt.demo_transcript("triase" if r.purpose == "triage" else "konsultasi")
        call = CallRecord("stt", "demo", "demo", "demo")
    else:
        if r.status != "VERIFIED":
            raise ProviderError("AUDIO_DELETED", "Rekamannya sudah dihapus.")
        ext = r.mime.split("/")[1]
        segments, call = stt.transcribe(audio.load(job.org, r.id, r.chunks), r.mime, f"rekaman.{ext}")
    with tenant_session(job.ctx) as s:
        _set(s, job)
        _call(s, job, call)
        s.add(Transcript(organization_id=job.org, facility_id=job.fac, recording_id=r.id, segments=segments))
        features.record(s, s.get(Unit, job.unit), FITUR[r.purpose], "transcript", r.id, duration_ms=call.duration_ms)
    return segments


def _masked(job: Job, segments: list[dict]) -> tuple[Deidentifier, list[dict]]:
    with tenant_session(job.ctx) as s:
        d = _deid(s, s.get(Encounter, job.encounter))
    return d, d.deidentify_segments(segments)


def _suggest(job: Job, segments: list[dict]) -> None:
    speakers = list(dict.fromkeys(x["speaker"] for x in segments))
    _, aman = _masked(job, segments)
    try:
        usulan, call = llm.suggest_roles(stt.to_text(aman), speakers)
    except ProviderError as e:      # hanya bantuan: tanpa usulan, pengguna tetap bisa memilih sendiri
        usulan, call = {}, e.call
    with tenant_session(job.ctx) as s:
        _set(s, job, "AWAITING_SPEAKERS", next_at=None, lease=None, error_code=None)
        _call(s, job, call)
        s.execute(update(Transcript).where(Transcript.recording_id == job.recording)
                  .values(suggested_roles={x: usulan.get(x, stt.UNKNOWN) for x in speakers}))


def _triage(job: Job, segments: list[dict]) -> None:
    _stage(job, "DEIDENTIFYING")
    d, aman = _masked(job, segments)
    _stage(job, "EXTRACTING")
    hasil, call = llm.extract_triase(stt.to_text(aman))
    hasil = evidence.attach(d.reidentify(hasil), segments)
    with tenant_session(job.ctx) as s:
        _stop(s, job, "READY_FOR_REVIEW", error_code=None)
        _call(s, job, call)
        s.execute(update(Transcript).where(Transcript.recording_id == job.recording)
                  .values(triage_draft=soap.triage_from_ai(hasil)))
        features.record(s, s.get(Unit, job.unit), "scribe.triage", "draft", job.recording,
                        duration_ms=call.duration_ms)


def _soap(job: Job, segments: list[dict], roles: dict[str, str]) -> None:
    _stage(job, "DEIDENTIFYING")
    d, aman = _masked(job, segments)
    with tenant_session(job.ctx) as s:
        data = confirmed_triage(s, job.encounter)
    triase = soap.from_triage(data) if data else None
    _stage(job, "DRAFTING")
    isi, call = llm.generate_soap(stt.to_text(aman, roles), d.deidentify_values(triase) if triase else None)
    with tenant_session(job.ctx) as s:      # biaya tercatat walaupun langkah berikutnya gagal
        _set(s, job, "VALIDATING")
        _call(s, job, call)
    isi = evidence.attach(d.reidentify(isi), segments, triase)
    with tenant_session(job.ctx) as s:
        # Kunjungan dikunci lebih dulu, sama seperti saat dokter membuat catatan manual, jadi tidak ada draf ganda.
        e = s.scalar(select(Encounter).where(Encounter.id == job.encounter).with_for_update())
        _stop(s, job, "READY_FOR_REVIEW", error_code=None)
        if n := draft_of(s, e.id):
            n.ai_soap = isi         # dokter sudah menulis sendiri: draf AI ditawarkan, tidak menimpa
        elif not approved_of(s, e.id):
            n = Note(organization_id=job.org, facility_id=job.fac, encounter_id=e.id, origin="AI", soap=isi,
                     ai_soap=isi, created_by=e.doctor_id)
            s.add(n)
            s.flush()
            save_revision(s, n, e.doctor_id)
        features.record(s, s.get(Unit, job.unit), "scribe.soap", "draft", job.recording, duration_ms=call.duration_ms)


# ---------- perawatan berkala ----------
def _audit(s: Session, org: UUID, fac: UUID | None, action: str, tipe: str, target: UUID, detail: dict) -> None:
    s.add(AuditLog(organization_id=org, facility_id=fac, actor_name="Sistem", actor_role="system", action=action,
                   target_type=tipe, target_id=target, result="ok", detail=detail, ip="", user_agent="",
                   correlation_id=uuid4()))


def purge() -> int:
    """Hapus audio dan transkrip sesuai masa simpan fasilitas (D-6). Catatan yang disetujui tidak disentuh."""
    with _platform() as s:
        fasilitas = s.execute(select(Facility.organization_id, Facility.id, Facility.audio_days,
                                     Facility.transcript_days)).all()
    jumlah = 0
    for org, fac, hari_audio, hari_transkrip in fasilitas:
        with tenant_session(TenantContext(org, fac, (fac,))) as s:
            disetujui = select(Note.id).where(
                Note.encounter_id == Recording.encounter_id, Note.previous_id.is_(None),
                Note.approved_at < func.now() - timedelta(days=hari_audio)).exists()
            for r in s.scalars(select(Recording).where(Recording.status != "DELETED", or_(
                    Recording.created_at < func.now() - AUDIO_MAKS, disetujui)).with_for_update(skip_locked=True)):
                audio.delete(org, r.id)
                r.status, r.deleted_at = "DELETED", func.now()
                _audit(s, org, fac, "recording.purge", "recording", r.id, {})
                jumlah += 1
            for t in s.scalars(select(Transcript).where(
                    Transcript.purged_at.is_(None),
                    Transcript.created_at < func.now() - timedelta(days=hari_transkrip))):
                t.segments, t.suggested_roles, t.triage_draft, t.purged_at = [], {}, None, func.now()
                _audit(s, org, fac, "transcript.purge", "recording", t.recording_id, {})
                s.execute(update(AiJob).where(AiJob.recording_id == t.recording_id, AiJob.status.not_in(JOB_SELESAI))
                          .values(status="EXPIRED", next_at=None, lease=None, finished_at=func.now()))
                jumlah += 1
    return jumlah


def _admin_emails(org: UUID, fac: UUID | None) -> set[str]:
    with tenant_session(TenantContext(org)) as s:
        return set(s.scalars(select(User.email).join(UserRole, UserRole.user_id == User.id).where(
            User.status == "active", UserRole.role.in_(("organization_admin", "facility_admin")),
            or_(UserRole.facility_id.is_(None), UserRole.facility_id == fac if fac else text("true")))))


def notify_expiring() -> int:
    """Email ke admin RS saat paket tersisa 30, 14, 7, dan 1 hari. Tiap ambang hanya sekali."""
    if not settings.smtp_host:
        return 0        # tanpa email, peringatannya tetap tampil di halaman paket
    kirim = []
    with _platform() as s:
        semua = s.scalars(select(Entitlement).where(Entitlement.revoked_at.is_(None))).all()
        for e in semua:
            sisa = (e.ends_on - features.today(str(features.zone(s, e.facility_id)))).days
            ambang = next((a for a in AMBANG if 0 <= sisa <= a), None)
            if ambang is None or any(
                    x.organization_id == e.organization_id and x.feature == e.feature and x.ends_on > e.ends_on
                    and x.facility_id in (None, e.facility_id) and x.unit_id in (None, e.unit_id) for x in semua):
                continue
            if s.scalar(insert(EntitlementNotice).values(
                    organization_id=e.organization_id, entitlement_id=e.id, ends_on=e.ends_on, days=ambang)
                    .on_conflict_do_nothing(constraint="uq_entitlement_notices").returning(EntitlementNotice.id)):
                kirim.append((e.organization_id, e.facility_id, features.CATALOG[e.feature].name, e.ends_on, sisa))
    for org, fac, nama, akhir, sisa in kirim:
        for email in _admin_emails(org, fac):
            mailer.send_expiring(email, nama, akhir, sisa)
    return len(kirim)


def watch() -> int:
    """Cari kejadian tidak wajar. SEV-1 dan SEV-2 langsung diberitahukan lewat email."""
    with _platform() as s:
        baru = [(a.organization_id, a.facility_id, a.severity, security.RULES[a.rule].title.format(n=a.count))
                for a in security.scan(s)]
        s.execute(delete(Report).where(Report.expires_at < func.now()))
    if settings.smtp_host:
        for org, fac, tingkat, judul in baru:
            if tingkat in ("SEV-1", "SEV-2"):
                for email in _admin_emails(org, fac):
                    mailer.send_alert(email, tingkat, judul)
    return len(baru)


def maintenance() -> None:
    """Satu worker saja yang mengerjakannya, walaupun server berjalan lebih dari satu."""
    with _platform() as s:
        if s.scalar(text("SELECT pg_try_advisory_xact_lock(5020260)")):
            purge()
            notify_expiring()


def _loop(stop: threading.Event, utama: bool) -> None:
    jeda, rawat, pantau = 0.0, 0.0, 0.0
    while not stop.wait(jeda):
        try:
            kini = time.monotonic()
            if utama and kini >= rawat:
                rawat = kini + 3600
                maintenance()
            if utama and kini >= pantau:
                pantau = kini + 300
                watch()
            jeda = 0.0 if run_once() else 2.0
        except (SQLAlchemyError, OSError) as e:
            # Database mati atau belum dimigrasi: coba lagi nanti, tanpa memenuhi log.
            log.warning("Worker menunggu: %s", type(e).__name__)
            jeda = 30.0
        except Exception as e:      # noqa: BLE001
            log.error("Worker gagal: %s", type(e).__name__)
            jeda = 30.0


@contextmanager
def running() -> Iterator[None]:
    stop = threading.Event()
    if settings.database_url:
        for i in range(settings.worker_threads):
            threading.Thread(target=_loop, args=(stop, i == 0), name=f"worker-{i}", daemon=True).start()
    try:
        yield
    finally:
        stop.set()
