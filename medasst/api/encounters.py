"""Kunjungan, persetujuan rekaman, dan triase (S-08 sampai S-12)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import AwareDatetime, BaseModel, Field, model_validator
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from .. import features
from ..auth.service import Principal
from ..db.models import (
    ENCOUNTER_STATUS,
    AiJob,
    Consent,
    Encounter,
    EncounterEvent,
    Facility,
    Note,
    Patient,
    Recording,
    Triage,
    Unit,
    User,
)
from .core import Cursor, Limit, audit, idempotent, page, permission, tx
from .errors import ApiError, not_found
from .facilities import current_consent, get_unit, unit_doctors
from .patients import active_allergies, add_allergy, get_patient, next_number, summary

router = APIRouter(prefix="/encounters", tags=["encounters"])
Reason = Annotated[str, Field(min_length=5, max_length=500)]
Text300 = Annotated[str, Field(min_length=1, max_length=300)]
SELESAI = {"SELESAI", "BATAL"}
REKAMAN = {"triage": "triage.write", "consultation": "note.write"}      # tujuan rekaman -> izin
JOB_SELESAI = ("READY_FOR_REVIEW", "FAILED", "CANCELLED", "EXPIRED")

# Perpindahan yang boleh diminta langsung: (dari, ke) -> (role, wajib alasan). TRIASE ke MENUNGGU_DOKTER tanpa alasan
# hanya lewat konfirmasi triase, dan SELESAI hanya lewat persetujuan catatan.
_REG, _NURSE, _DOC = "registration", "nurse", "doctor"
TRANSITIONS: dict[tuple[str, str], tuple[set[str], bool]] = {
    ("TERDAFTAR", "MENUNGGU_TRIASE"): ({_REG, _NURSE}, False),
    ("TERDAFTAR", "TRIASE"): ({_NURSE}, False),
    ("MENUNGGU_TRIASE", "TRIASE"): ({_NURSE}, False),
    ("TERDAFTAR", "MENUNGGU_DOKTER"): ({_REG, _NURSE, _DOC}, True),
    ("MENUNGGU_TRIASE", "MENUNGGU_DOKTER"): ({_NURSE, _DOC}, True),
    ("TRIASE", "MENUNGGU_DOKTER"): ({_NURSE, _DOC}, True),
    ("MENUNGGU_DOKTER", "KONSULTASI"): ({_DOC}, False),
    ("KONSULTASI", "MENUNGGU_REVIEW"): ({_DOC}, False),
    ("MENUNGGU_REVIEW", "KONSULTASI"): ({_DOC}, False),
}
_AWAL = ("TERDAFTAR", "MENUNGGU_TRIASE", "TRIASE", "MENUNGGU_DOKTER")
for _s in _AWAL:
    TRANSITIONS[_s, "BATAL"] = TRANSITIONS[_s, "DITUNDA"] = ({_REG, _NURSE, _DOC}, True)
for _s in ("KONSULTASI", "MENUNGGU_REVIEW"):
    TRANSITIONS[_s, "BATAL"] = TRANSITIONS[_s, "DITUNDA"] = ({_DOC}, True)
TRANSITIONS["DITUNDA", "BATAL"] = ({_REG, _NURSE, _DOC}, True)


class ConsentIn(BaseModel):
    status: Literal["granted", "refused", "withdrawn"]
    given_by: Text300
    relationship: Text300
    text_version: Annotated[str, Field(max_length=20)]


class EncounterIn(BaseModel):
    patient_id: UUID
    unit_id: UUID
    doctor_id: UUID
    payer: Text300
    consent: ConsentIn | None = None
    occurred_at: AwareDatetime | None = None        # untuk formulir kertas yang dimasukkan kemudian


class TransitionIn(BaseModel):
    to: Literal[ENCOUNTER_STATUS]
    reason: Reason | None = None


class _Field(BaseModel):
    value: Any
    source: Literal["AI", "MANUAL"] = "MANUAL"
    quote: Annotated[str, Field(max_length=1000)] | None = None
    needs_confirmation: bool = False


class Angka(_Field):
    value: Annotated[float, Field(ge=0, lt=10000, allow_inf_nan=False)]


class Teks(_Field):
    value: Annotated[str, Field(max_length=2000)]


class AllergyItem(BaseModel):
    substance: Annotated[str, Field(min_length=2, max_length=200)]
    reaction: Annotated[str, Field(max_length=300)] = ""


Vital = Literal["systolic", "diastolic", "pulse", "temperature", "respiratory_rate", "spo2", "weight", "height",
                "glucose", "pain"]


class TriageIn(BaseModel):
    """Satuan tetap: mmHg, x/menit, derajat C, x/menit, %, kg, cm, mg/dL, dan skala 0 sampai 10."""
    vitals: dict[Vital, Angka] = {}
    chief_complaint: Teks | None = None
    notes: Annotated[str, Field(max_length=5000)] = ""
    allergy_status: Literal["unknown", "none", "present"] = "unknown"
    allergies: Annotated[list[AllergyItem], Field(max_length=50)] = []

    @model_validator(mode="after")
    def _alergi(self):
        if bool(self.allergies) != (self.allergy_status == "present"):
            raise ValueError("daftar alergi tidak cocok dengan statusnya")
        return self


# ---------- bantu ----------
def get_encounter(s: Session, p: Principal, encounter_id: UUID, izin: str, *, lock: bool = False) -> Encounter:
    q = select(Encounter).where(Encounter.id == encounter_id)
    e = s.scalar(q.with_for_update() if lock else q)
    if not e:
        raise not_found("Kunjungan")
    p.require(izin, e.facility_id, e.unit_id)
    return e


def require_open(e: Encounter) -> None:
    if e.status in SELESAI:
        raise ApiError(409, "ENCOUNTER_CLOSED", "Kunjungan ini sudah selesai atau dibatalkan.")


def active_consent(s: Session, encounter_id: UUID) -> Consent | None:
    return s.scalar(select(Consent).where(Consent.encounter_id == encounter_id)
                    .order_by(Consent.created_at.desc(), Consent.id).limit(1))


def move(s: Session, p: Principal, e: Encounter, ke: str, reason: str | None = None) -> None:
    s.add(EncounterEvent(organization_id=e.organization_id, facility_id=e.facility_id, encounter_id=e.id,
                         from_status=e.status, to_status=ke, reason=reason, actor_id=p.user_id))
    audit(s, p, "encounter.transition", "encounter", e.id, facility_id=e.facility_id, unit_id=e.unit_id,
          detail={"from": e.status, "to": ke})
    e.held_from = e.status if ke == "DITUNDA" else None
    e.status = ke
    if ke in SELESAI:
        e.closed_at = func.now()
    if ke == "BATAL":
        cancel_jobs(s, e.id, "ENCOUNTER_CANCELLED")
    s.flush()


def cancel_jobs(s: Session, encounter_id: UUID, code: str) -> None:
    """Hentikan AI, mis. saat persetujuan dicabut. Worker yang sedang bekerja membuang hasilnya."""
    for j in s.scalars(select(AiJob).where(AiJob.encounter_id == encounter_id, AiJob.status.not_in(JOB_SELESAI))
                       .with_for_update()):
        j.status, j.error_code, j.next_at, j.lease, j.finished_at = "CANCELLED", code, None, None, func.now()
        j.retryable = False


def _latest_job(s: Session, encounter_id: UUID, purposes: tuple[str, ...] = tuple(REKAMAN)) -> AiJob | None:
    """Pekerjaan terbaru. Yang dibatalkan tidak dihitung, supaya pengguna bisa merekam ulang."""
    return s.scalar(select(AiJob).join(Recording, Recording.id == AiJob.recording_id).where(
        AiJob.encounter_id == encounter_id, AiJob.status != "CANCELLED", Recording.purpose.in_(purposes))
        .order_by(AiJob.created_at.desc()).limit(1))


def triage_view(s: Session, t: Triage | None) -> dict | None:
    if not t:
        return None
    return {**t.data, "confirmed_at": t.confirmed_at,
            "confirmed_by": t.confirmed_by and s.get(User, t.confirmed_by).full_name}


def _summary(s: Session, e: Encounter) -> dict:
    dokter, izin, job = s.get(User, e.doctor_id), active_consent(s, e.id), _latest_job(s, e.id)
    return {"id": e.id, "queue_no": f"{e.queue_no:03d}", "status": e.status, "registered_at": e.created_at,
            "patient": summary(s.get(Patient, e.patient_id)),
            "unit": {"id": e.unit_id, "name": s.get(Unit, e.unit_id).name},
            "doctor": {"id": dokter.id, "full_name": dokter.full_name}, "payer": e.payer,
            "consent": izin and izin.status, "ai_status": job and job.status}


def view(s: Session, p: Principal, e: Encounter) -> dict:
    s.refresh(e)
    out = {**_summary(s, e), "facility_id": e.facility_id, "triage_skipped_reason": e.triage_skipped_reason,
           "held_from": e.held_from, "occurred_at": e.occurred_at, "consents": [], "triage": None,
           "recording_id": None, "job_id": None, "note_id": None}
    if p.can("consent.write", e.facility_id, e.unit_id) or p.can("note.read", e.facility_id, e.unit_id):
        out["consents"] = [
            {"status": c.status, "given_by": c.given_by, "relationship": c.relationship,
             "text_version": c.text_version, "at": c.created_at}
            for c in s.scalars(select(Consent).where(Consent.encounter_id == e.id).order_by(Consent.created_at))]
    if p.can("triage.read", e.facility_id, e.unit_id):
        out["triage"] = triage_view(s, s.scalar(select(Triage).where(Triage.encounter_id == e.id)))
    # Perawat melihat pekerjaan triase, dokter melihat pekerjaan konsultasi.
    boleh = tuple(k for k, izin in REKAMAN.items() if p.can(izin, e.facility_id, e.unit_id))
    if job := _latest_job(s, e.id, boleh):
        out["job_id"], out["recording_id"] = job.id, job.recording_id
    if p.can("note.read", e.facility_id, e.unit_id):
        q = select(Note.id).where(Note.encounter_id == e.id, Note.status != "VOIDED")
        if not p.can("note.write", e.facility_id, e.unit_id):
            q = q.where(Note.status == "APPROVED")
        # Koreksi yang sedang ditulis didahulukan dari versi yang masih berlaku.
        out["note_id"] = s.scalar(q.order_by(Note.created_at.desc()).limit(1))
    return out


def scope(p: Principal, izin: str, model=Encounter):
    """Syarat SQL: hanya fasilitas dan poli tempat pengguna punya izin ini."""
    bagian = [and_(model.facility_id == m["facility"]["id"], model.unit_id == m["unit"]["id"]) if m["unit"]
              else model.facility_id == m["facility"]["id"]
              for m in p.memberships if m["facility"] and p.can(izin, m["facility"]["id"], (m["unit"] or {}).get("id"))]
    return or_(False, *bagian)


# ---------- kunjungan ----------
@router.get("")
def list_encounters(p: Principal = permission("encounter.read"), unit_id: UUID | None = None,
                    date: date | None = None, status: Literal[ENCOUNTER_STATUS] | None = None,
                    cursor: Cursor = None, limit: Limit = 100) -> dict:
    with tx(p) as s:
        q = select(Encounter).where(scope(p, "encounter.read"))
        if unit_id:
            q = q.where(Encounter.unit_id == get_unit(s, p, unit_id).id)
        if status:
            q = q.where(Encounter.status == status)
        if date:
            q = q.where(Encounter.visit_date == date)
        else:       # tanpa tanggal: kunjungan hari ini di zona waktu masing-masing fasilitas
            q = q.where(or_(False, *[and_(Encounter.facility_id == f, Encounter.visit_date == features.today(tz))
                                     for f, tz in s.execute(select(Facility.id, Facility.timezone).where(
                                         Facility.id.in_(p.ctx.facility_ids)))]))
        return page(s, q, Encounter.created_at, Encounter.id, lambda e: _summary(s, e), cursor, limit,
                    descending=False)


@router.post("", status_code=201)
def create(body: EncounterIn, request: Request, p: Principal = permission("encounter.create")) -> dict:
    with tx(p) as s:
        def run():
            unit = get_unit(s, p, body.unit_id, "encounter.create")
            pasien = get_patient(s, p, body.patient_id, "patient.read", lock=True)
            if pasien.facility_id != unit.facility_id:
                raise not_found("Pasien")
            if pasien.merged_into_id:
                raise ApiError(409, "PATIENT_MERGED", "Data pasien ini sudah digabung ke pasien lain.")
            if unit.status != "active":
                raise ApiError(409, "UNIT_INACTIVE", "Poli ini sedang tidak aktif.")
            if body.doctor_id not in {d.id for d in unit_doctors(s, unit)}:
                raise ApiError(422, "NOT_A_DOCTOR", "Pengguna itu bukan dokter di poli ini.")
            hari = features.today(s.get(Facility, unit.facility_id).timezone)
            if body.occurred_at:
                if body.occurred_at > datetime.now(body.occurred_at.tzinfo):
                    raise ApiError(422, "INVALID_TIME", "Waktu kejadian belum terjadi.")
                hari = body.occurred_at.astimezone(features.zone(s, unit.facility_id)).date()
            ganda = s.scalar(select(Encounter.id).where(
                Encounter.patient_id == pasien.id, Encounter.unit_id == unit.id, Encounter.visit_date == hari,
                Encounter.status.not_in(SELESAI)).limit(1))
            if ganda:
                raise ApiError(409, "ENCOUNTER_EXISTS", "Pasien ini masih punya kunjungan yang berjalan di poli ini.",
                               fields={"encounter_id": ganda})
            e = Encounter(organization_id=p.organization_id, facility_id=unit.facility_id, unit_id=unit.id,
                          patient_id=pasien.id, doctor_id=body.doctor_id, payer=body.payer.strip(), visit_date=hari,
                          queue_no=next_number(s, p, unit.facility_id, f"queue:{unit.id}:{hari}"),
                          occurred_at=body.occurred_at, created_by=p.user_id)
            s.add(e)
            s.flush()
            audit(s, p, "encounter.create", "encounter", e.id, facility_id=e.facility_id, unit_id=e.unit_id)
            features.record(s, unit, "core.records", "registered", e.id, p=p)
            if body.consent:
                _add_consent(s, p, e, body.consent)
            return view(s, p, e)
        return idempotent(s, p, request, body, run)


@router.get("/{encounter_id}")
def read(encounter_id: UUID, p: Principal = permission("encounter.read")) -> dict:
    with tx(p) as s:
        e = get_encounter(s, p, encounter_id, "encounter.read")
        audit(s, p, "encounter.view", "encounter", e.id, facility_id=e.facility_id, unit_id=e.unit_id)
        return view(s, p, e)


@router.post("/{encounter_id}/transitions")
def transition(encounter_id: UUID, body: TransitionIn, p: Principal = permission("encounter.transition")) -> dict:
    with tx(p) as s:
        e = get_encounter(s, p, encounter_id, "encounter.transition", lock=True)
        if e.status == "DITUNDA" and body.to == e.held_from:
            roles, alasan = TRANSITIONS[e.held_from, "DITUNDA"][0], False
        elif (e.status, body.to) in TRANSITIONS:
            roles, alasan = TRANSITIONS[e.status, body.to]
        else:
            raise ApiError(409, "INVALID_TRANSITION", "Perpindahan status itu tidak bisa dilakukan dari sini.",
                           fields={"from": e.status, "to": body.to})
        if not any(m["role"] in roles and m["facility"]["id"] == e.facility_id
                   and (not m["unit"] or m["unit"]["id"] == e.unit_id) for m in p.memberships if m["facility"]):
            raise ApiError(403, "FORBIDDEN", "Akunmu tidak punya izin untuk ini.")
        lewati = body.to == "MENUNGGU_DOKTER" and e.status != "DITUNDA"
        if lewati and _confirmed(s, e):
            alasan = lewati = False
        if alasan and not body.reason:
            raise ApiError(422, "REASON_REQUIRED", "Tulis alasannya.")
        if body.to == "KONSULTASI" and e.doctor_id != p.user_id:
            if not body.reason:
                raise ApiError(422, "REASON_REQUIRED", "Kunjungan ini milik dokter lain. Tulis alasan mengambil alih.",
                               fields={"doctor_id": e.doctor_id})
            e.doctor_id = p.user_id
            audit(s, p, "encounter.takeover", "encounter", e.id, facility_id=e.facility_id, unit_id=e.unit_id)
        if lewati:
            e.triage_skipped_reason = body.reason
        move(s, p, e, body.to, body.reason)
        return view(s, p, e)


def _confirmed(s: Session, e: Encounter) -> bool:
    return bool(s.scalar(select(Triage.confirmed_at).where(Triage.encounter_id == e.id)))


# ---------- persetujuan ----------
def _add_consent(s: Session, p: Principal, e: Encounter, body: ConsentIn) -> None:
    teks, versi = current_consent(s, e.facility_id)
    lama = active_consent(s, e.id)
    if body.status == "withdrawn":
        if not lama or lama.status != "granted":
            raise ApiError(409, "NO_ACTIVE_CONSENT", "Tidak ada persetujuan yang bisa dicabut.")
        teks, versi = lama.text, lama.text_version
        cancel_jobs(s, e.id, "CONSENT_WITHDRAWN")
    elif body.text_version != versi:
        raise ApiError(409, "CONSENT_TEXT_CHANGED", "Teks persetujuan sudah berubah. Bacakan versi yang baru.",
                       fields={"consent_version": versi})
    s.add(Consent(organization_id=e.organization_id, facility_id=e.facility_id, encounter_id=e.id, status=body.status,
                  given_by=body.given_by.strip(), relationship=body.relationship.strip(), text_version=versi,
                  text=teks, recorded_by=p.user_id, created_at=func.clock_timestamp()))
    s.flush()
    audit(s, p, f"consent.{body.status}", "encounter", e.id, facility_id=e.facility_id, unit_id=e.unit_id,
          detail={"text_version": versi})
    if body.status == "granted":
        features.record(s, s.get(Unit, e.unit_id), "scribe.soap", "consent", e.id, p=p)


@router.post("/{encounter_id}/consents")
def add_consent(encounter_id: UUID, body: ConsentIn, p: Principal = permission("consent.write")) -> dict:
    """Penolakan dan pencabutan tidak mengubah status kunjungan, jadi pelayanan tetap berjalan."""
    with tx(p) as s:
        e = get_encounter(s, p, encounter_id, "consent.write", lock=True)
        if body.status != "withdrawn":
            require_open(e)
        _add_consent(s, p, e, body)
        return view(s, p, e)


# ---------- triase ----------
@router.put("/{encounter_id}/triage")
def save_triage(encounter_id: UUID, body: TriageIn, p: Principal = permission("triage.write")) -> dict:
    with tx(p) as s:
        e = get_encounter(s, p, encounter_id, "triage.write", lock=True)
        if e.status not in _AWAL:
            raise ApiError(409, "TRIAGE_CLOSED", "Triase tidak bisa diubah setelah konsultasi dimulai.")
        t = s.scalar(select(Triage).where(Triage.encounter_id == e.id))
        if not t:
            t = Triage(organization_id=e.organization_id, facility_id=e.facility_id, encounter_id=e.id)
            s.add(t)
        # Perubahan setelah konfirmasi harus dikonfirmasi lagi.
        t.data, t.updated_by, t.confirmed_at, t.confirmed_by = body.model_dump(mode="json"), p.user_id, None, None
        s.flush()
        audit(s, p, "triage.save", "encounter", e.id, facility_id=e.facility_id, unit_id=e.unit_id)
        if e.status in ("TERDAFTAR", "MENUNGGU_TRIASE"):
            move(s, p, e, "TRIASE")
        return view(s, p, e)


@router.post("/{encounter_id}/triage/confirm")
def confirm_triage(encounter_id: UUID, p: Principal = permission("triage.write")) -> dict:
    with tx(p) as s:
        e = get_encounter(s, p, encounter_id, "triage.write", lock=True)
        t = s.scalar(select(Triage).where(Triage.encounter_id == e.id))
        if not t or e.status not in _AWAL:
            raise ApiError(409, "TRIAGE_NOT_READY", "Simpan triase dulu sebelum mengonfirmasi.")
        if t.confirmed_at:
            return view(s, p, e)
        if not t.data["vitals"] and not t.data["chief_complaint"]:
            raise ApiError(422, "TRIAGE_EMPTY", "Isi keluhan utama atau minimal satu tanda vital.")
        _sync_allergies(s, p, e, t.data)
        t.confirmed_at, t.confirmed_by = func.now(), p.user_id
        audit(s, p, "triage.confirm", "encounter", e.id, facility_id=e.facility_id, unit_id=e.unit_id)
        s.flush()
        if e.status == "TRIASE":
            move(s, p, e, "MENUNGGU_DOKTER")
        if any(v["source"] == "AI" for v in [*t.data["vitals"].values(), t.data["chief_complaint"] or {"source": ""}]):
            features.record(s, s.get(Unit, e.unit_id), "scribe.triage", "confirmed", e.id, p=p)
        return view(s, p, e)


def _sync_allergies(s: Session, p: Principal, e: Encounter, data: dict) -> None:
    pasien = s.scalar(select(Patient).where(Patient.id == e.patient_id).with_for_update())
    tercatat = {a.substance.lower() for a in active_allergies(s, pasien.id)}
    if data["allergy_status"] == "none":
        if tercatat:
            raise ApiError(409, "ALLERGY_CONFLICT",
                           "Pasien ini punya alergi yang tercatat. Periksa lagi sebelum menulis tidak ada alergi.")
        pasien.allergy_status = "none"
    for a in data["allergies"]:
        if a["substance"].strip().lower() not in tercatat:
            add_allergy(s, p, pasien, a["substance"], a["reaction"])
