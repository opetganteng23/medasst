"""Catatan SOAP: tulis, periksa, setujui, koreksi, dan salin (S-15)."""
from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid5

from fastapi import APIRouter, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import evidence, features, safety, soap
from ..auth import service
from ..auth.service import Principal
from ..db.models import (
    Encounter,
    FindingResolution,
    Note,
    NoteRevision,
    Patient,
    Recording,
    Transcript,
    Triage,
    Unit,
    User,
)
from ..export import to_text
from ..validators import _icd10_list
from .core import SignedIn, audit, idempotent, items, permission, tx
from .encounters import get_encounter, move
from .errors import ApiError, not_found, request_info
from .patients import ReasonIn, active_allergies, get_patient, same_person

router = APIRouter(tags=["notes"])
DRAF = ("DRAFT", "IN_REVIEW")
# SELESAI ikut di sini untuk koreksi, dan untuk menulis ulang catatan yang dibatalkan sesudah kunjungan selesai.
BOLEH_DITULIS = ("KONSULTASI", "MENUNGGU_REVIEW", "SELESAI")


class NotePatch(BaseModel):
    version: int
    soap: dict


class ApproveIn(BaseModel):
    version: int
    password: Annotated[str, Field(min_length=1, max_length=1024)]


class ResolveIn(ReasonIn):
    note_id: UUID


# ---------- bantu ----------
def get_note(s: Session, p: Principal, note_id: UUID, izin: str, *, lock: bool = False) -> tuple[Note, Encounter]:
    q = select(Note).where(Note.id == note_id)
    n = s.scalar(q.with_for_update() if lock else q)
    if not n:
        raise not_found("Catatan")
    e = get_encounter(s, p, n.encounter_id, izin)
    if n.status in DRAF and not p.can("note.write", e.facility_id, e.unit_id):
        raise ApiError(403, "FORBIDDEN", "Catatan ini belum disetujui dokter.")
    return n, e


def _require_author(p: Principal, n: Note, e: Encounter) -> None:
    """Hanya dokter yang menangani, atau yang membuat koreksinya."""
    if p.user_id not in (e.doctor_id, n.created_by):
        raise ApiError(403, "NOT_ATTENDING", "Hanya dokter yang menangani kunjungan ini yang bisa mengubahnya.")


def _editable(n: Note) -> None:
    if n.status not in DRAF:
        raise ApiError(409, "NOTE_LOCKED", "Catatan ini sudah final. Buat koreksi bila perlu diubah.")


def _same_version(n: Note, version: int) -> None:
    if n.version != version:
        raise ApiError(409, "NOTE_VERSION_CONFLICT", "Catatan telah berubah. Muat ulang sebelum menyimpan.",
                       fields={"version": n.version})


def confirmed_triage(s: Session, encounter_id: UUID) -> dict | None:
    t = s.scalar(select(Triage).where(Triage.encounter_id == encounter_id, Triage.confirmed_at.is_not(None)))
    return t.data if t else None


def transcript_segments(s: Session, n: Note) -> list[dict]:
    """Transkrip asli. Setelah masa simpannya habis, kutipan yang sudah terbukti pada draf AI menjadi gantinya, jadi
    koreksi catatan lama tetap bisa diperiksa."""
    out = [seg for t in s.scalars(select(Transcript).join(Recording, Recording.id == Transcript.recording_id).where(
        Recording.encounter_id == n.encounter_id, Recording.purpose == "consultation")
        .order_by(Transcript.created_at.desc())) for seg in t.segments]
    if not out and n.ai_soap:
        out = [{"id": i["source_id"], "text": i["bukti"], "start_ms": i["start_ms"], "end_ms": i["end_ms"]}
               for _, i in evidence.iter_items(n.ai_soap) if i["bukti_valid"] and i["bukti"]]
    return out


def findings(s: Session, n: Note, isi: dict) -> list[dict]:
    """Jalankan semua aturan terhadap `isi` dan pasangkan dengan alasan yang sudah ditulis dokter."""
    e = s.get(Encounter, n.encounter_id)
    pasien, triase = s.get(Patient, e.patient_id), confirmed_triage(s, e.id)
    evidence.attach(isi, transcript_segments(s, n), soap.from_triage(triase) if triase else None)
    hasil = safety.evaluate(n.id, isi, safety.Context(
        sex=pasien.sex, allergy_status=pasien.allergy_status,
        allergies=[a.substance for a in active_allergies(s, pasien.id)],
        vitals={k: v["value"] for k, v in triase["vitals"].items()} if triase else {}))
    alasan = {r.finding_id: r for r in s.scalars(select(FindingResolution).where(FindingResolution.note_id == n.id))}
    for f in hasil:
        if r := alasan.get(f["id"]):
            f["resolution"] = {"reason": r.reason, "by": s.get(User, r.resolved_by).full_name, "at": r.created_at}
    return hasil


def _unresolved(hasil: list[dict]) -> list[dict]:
    return [f for f in hasil if f["blocking"] and not f["resolution"]]


def view(s: Session, n: Note) -> dict:
    s.refresh(n)
    isi = deepcopy(n.soap)
    # Catatan final menampilkan hasil pemeriksaan pada saat disetujui, bukan dihitung ulang dengan aturan baru.
    hasil = n.findings if n.findings is not None else [] if n.status == "VOIDED" else findings(s, n, isi)
    berikut = s.scalar(select(Note.id).where(Note.previous_id == n.id, Note.status != "VOIDED")
                       .order_by(Note.created_at.desc()).limit(1))
    lama = n.previous_id and s.get(Note, n.previous_id)
    return {"id": n.id, "encounter_id": n.encounter_id, "status": n.status, "version": n.version, "origin": n.origin,
            "soap": isi, "findings": hasil,
            # Dokter sudah menulis sendiri saat draf AI selesai: draf AI ditawarkan, tidak menimpa.
            "ai_suggestion": n.ai_soap if n.origin == "MANUAL" and n.status in DRAF else None,
            "approved_by": n.approved_by and s.get(User, n.approved_by).full_name, "approved_at": n.approved_at,
            "amend_reason": n.amend_reason, "void_reason": n.void_reason, "previous_id": n.previous_id,
            "next_id": berikut, "copied_at": n.copied_at,
            "simrs_outdated": bool(lama and lama.copied_at and not n.copied_at)}


def save_revision(s: Session, n: Note, author_id: UUID) -> None:
    s.add(NoteRevision(organization_id=n.organization_id, facility_id=n.facility_id, note_id=n.id, version=n.version,
                       soap=n.soap, author_id=author_id))
    s.flush()


def _audit(s: Session, p: Principal, e: Encounter, n: Note, action: str, **detail) -> None:
    audit(s, p, action, "note", n.id, facility_id=e.facility_id, unit_id=e.unit_id,
          detail={"version": n.version, **detail})


def draft_of(s: Session, encounter_id: UUID) -> Note | None:
    return s.scalar(select(Note).where(Note.encounter_id == encounter_id, Note.status.in_(DRAF)))


def approved_of(s: Session, encounter_id: UUID) -> Note | None:
    return s.scalar(select(Note).where(Note.encounter_id == encounter_id, Note.status == "APPROVED"))


# ---------- tulis ----------
@router.get("/encounters/{encounter_id}/notes")
def list_notes(encounter_id: UUID, p: Principal = permission("note.read")) -> dict:
    """Semua versi, yang terbaru lebih dulu."""
    with tx(p) as s:
        e = get_encounter(s, p, encounter_id, "note.read")
        q = select(Note).where(Note.encounter_id == e.id).order_by(Note.created_at.desc())
        if not p.can("note.write", e.facility_id, e.unit_id):
            q = q.where(Note.status.not_in(DRAF), Note.approved_at.is_not(None))
        return items([{"id": n.id, "status": n.status, "version": n.version, "origin": n.origin,
                       "created_at": n.created_at, "approved_at": n.approved_at, "amend_reason": n.amend_reason,
                       "void_reason": n.void_reason} for n in s.scalars(q)])


@router.post("/encounters/{encounter_id}/notes")
def create(encounter_id: UUID, p: Principal = permission("note.write")) -> dict:
    """Catatan manual. Tidak bergantung pada AI, dan aman dipanggil ulang: draf yang ada dikembalikan."""
    with tx(p) as s:
        e = get_encounter(s, p, encounter_id, "note.write", lock=True)
        if ada := draft_of(s, e.id) or approved_of(s, e.id):
            return view(s, ada)
        if e.status not in BOLEH_DITULIS:
            raise ApiError(409, "NOT_IN_CONSULTATION", "Mulai konsultasinya dulu sebelum menulis catatan.")
        if p.user_id != e.doctor_id:
            raise ApiError(403, "NOT_ATTENDING", "Hanya dokter yang menangani kunjungan ini yang bisa menulisnya.")
        triase = confirmed_triage(s, e.id)
        n = Note(organization_id=e.organization_id, facility_id=e.facility_id, encounter_id=e.id, origin="MANUAL",
                 soap=soap.from_scratch(soap.from_triage(triase) if triase else None), created_by=p.user_id)
        s.add(n)
        s.flush()
        save_revision(s, n, p.user_id)
        _audit(s, p, e, n, "note.create")
        return view(s, n)


@router.get("/notes/{note_id}")
def read(note_id: UUID, p: Principal = permission("note.read")) -> dict:
    with tx(p) as s:
        n, e = get_note(s, p, note_id, "note.read")
        _audit(s, p, e, n, "note.view")
        return view(s, n)


@router.patch("/notes/{note_id}")
def update(note_id: UUID, body: NotePatch, p: Principal = permission("note.write")) -> dict:
    with tx(p) as s:
        n, e = get_note(s, p, note_id, "note.write", lock=True)
        _editable(n)
        _require_author(p, n, e)
        _same_version(n, body.version)
        try:
            baru = soap.parse(body.soap)
        except ValueError as err:
            raise ApiError(422, "VALIDATION_ERROR", "Ada isian yang belum benar.",
                           fields={"soap": str(err)[:500]}) from None
        n.soap = soap.mark_changes(baru, n.soap, n.ai_soap)
        n.version += 1
        n.status = "IN_REVIEW"
        s.flush()
        save_revision(s, n, p.user_id)
        _audit(s, p, e, n, "note.edit")
        if n.origin == "AI" or soap.uses_ai(n.soap):
            features.record(s, s.get(Unit, e.unit_id), "scribe.soap", "reviewed", n.id, p=p)
        return view(s, n)


@router.post("/notes/{note_id}/validate")
def validate(note_id: UUID, p: Principal = permission("note.write")) -> dict:
    with tx(p) as s:
        n, _ = get_note(s, p, note_id, "note.write")
        return items(view(s, n)["findings"])


@router.post("/safety-findings/{finding_id}/resolve")
def resolve(finding_id: UUID, body: ResolveIn, p: Principal = permission("note.write")) -> dict:
    with tx(p) as s:
        n, e = get_note(s, p, body.note_id, "note.write", lock=True)
        _editable(n)
        _require_author(p, n, e)
        f = next((f for f in findings(s, n, deepcopy(n.soap)) if f["id"] == finding_id), None)
        if not f:
            raise not_found("Temuan")
        if not f["bypassable"]:
            raise ApiError(409, "NOT_BYPASSABLE", "Temuan ini harus diperbaiki, tidak bisa dilewati dengan alasan.")
        if not f["resolution"]:
            s.add(FindingResolution(organization_id=n.organization_id, facility_id=n.facility_id, note_id=n.id,
                                    finding_id=finding_id, rule=f["rule"], reason=body.reason.strip(),
                                    resolved_by=p.user_id))
            s.flush()
            _audit(s, p, e, n, "safety.resolve", rule=f["rule"])
            features.record(s, s.get(Unit, e.unit_id), "core.safety", "resolved",
                            uuid5(n.id, str(finding_id)), p=p)
        return view(s, n)


# ---------- setujui, koreksi, batalkan ----------
@router.post("/notes/{note_id}/approve")
def approve(note_id: UUID, body: ApproveIn, p: Principal = permission("note.approve")) -> dict:
    service.confirm_password(p, body.password, request_info().ip)
    with tx(p) as s:
        n, e = get_note(s, p, note_id, "note.approve", lock=True)
        if n.status == "APPROVED" and n.approved_by == p.user_id and n.version == body.version:
            return view(s, n)       # tombol tertekan dua kali
        _editable(n)
        _require_author(p, n, e)
        _same_version(n, body.version)
        e = get_encounter(s, p, e.id, "note.approve", lock=True)
        if e.status not in BOLEH_DITULIS:
            raise ApiError(409, "NOT_IN_CONSULTATION", "Kunjungan ini tidak sedang dalam konsultasi.")
        isi = deepcopy(n.soap)
        hasil = findings(s, n, isi)
        if belum := _unresolved(hasil):
            raise ApiError(409, "NOTE_BLOCKED", f"Selesaikan {len(belum)} temuan sebelum menyetujui.",
                           fields={"findings": belum})
        if n.previous_id:
            lama = s.scalar(select(Note).where(Note.id == n.previous_id).with_for_update())
            if lama.status == "APPROVED":
                lama.status = "AMENDED"
                s.flush()
        n.soap, n.findings = isi, jsonable_encoder(hasil)
        n.status, n.approved_by, n.approved_at, n.content_hash = "APPROVED", p.user_id, func.now(), soap.digest(isi)
        s.flush()
        _audit(s, p, e, n, "note.approve", hash=n.content_hash, amended=bool(n.previous_id))
        unit = s.get(Unit, e.unit_id)
        for f in hasil:
            features.record(s, unit, "core.safety", "shown", uuid5(n.id, str(f["id"])), p=p)
        if n.origin == "AI" or soap.uses_ai(n.soap):
            features.record(s, unit, "scribe.soap", "reviewed", n.id, p=p)
            lama = round((datetime.now(UTC) - n.created_at).total_seconds() * 1000)
            features.record(s, unit, "scribe.soap", "approved", n.id, p=p, value=soap.changed_ratio(n.ai_soap, isi),
                            duration_ms=min(lama, 2**31 - 1))
        if e.status in ("KONSULTASI", "MENUNGGU_REVIEW"):
            move(s, p, e, "SELESAI")
            features.record(s, unit, "core.records", "completed", e.id, p=p)
        return view(s, n)


@router.post("/notes/{note_id}/amend")
def amend(note_id: UUID, body: ReasonIn, request: Request, p: Principal = permission("note.write")) -> dict:
    """Koreksi catatan final. Versi lama tetap berlaku sampai koreksinya disetujui."""
    with tx(p) as s:
        def run():
            n, e = get_note(s, p, note_id, "note.write", lock=True)
            if n.status != "APPROVED":
                raise ApiError(409, "NOT_APPROVED", "Hanya catatan yang berlaku yang bisa dikoreksi.")
            if draft_of(s, e.id):
                raise ApiError(409, "AMENDMENT_OPEN", "Sudah ada koreksi yang belum disetujui.")
            baru = Note(organization_id=n.organization_id, facility_id=n.facility_id, encounter_id=e.id,
                        origin=n.origin, soap=n.soap, ai_soap=n.ai_soap, previous_id=n.id, amend_reason=body.reason,
                        created_by=p.user_id)
            s.add(baru)
            s.flush()
            save_revision(s, baru, p.user_id)
            _audit(s, p, e, baru, "note.amend", previous=str(n.id))
            return view(s, baru)
        return idempotent(s, p, request, body, run)


@router.post("/notes/{note_id}/void")
def void(note_id: UUID, body: ReasonIn, p: Principal = permission("note.approve")) -> dict:
    """Batalkan draf atau catatan, mis. tertulis di pasien yang salah. Isinya tetap bisa dibaca."""
    with tx(p) as s:
        n, e = get_note(s, p, note_id, "note.approve", lock=True)
        _require_author(p, n, e)
        if n.status not in (*DRAF, "APPROVED"):
            raise ApiError(409, "NOTE_LOCKED", "Catatan ini sudah tidak berlaku.")
        n.status, n.void_reason = "VOIDED", body.reason
        s.flush()
        _audit(s, p, e, n, "note.void")
        return view(s, n)


# ---------- salin ke SIMRS ----------
def copy_text(s: Session, n: Note, e: Encounter) -> str:
    pasien = s.get(Patient, e.patient_id)
    return to_text(n.soap, pasien, s.get(User, n.approved_by).full_name, n.approved_at, features.zone(s, e.facility_id))


def _approved(n: Note) -> None:
    if n.status != "APPROVED":
        raise ApiError(409, "NOT_APPROVED", "Hanya catatan yang sudah disetujui dan masih berlaku yang bisa dipakai.")


@router.get("/notes/{note_id}/copy-text")
def read_copy_text(note_id: UUID, p: Principal = permission("note.approve")) -> dict:
    with tx(p) as s:
        n, e = get_note(s, p, note_id, "note.approve")
        _approved(n)
        x = s.get(Patient, e.patient_id)
        return {"mrn": x.mrn, "full_name": x.full_name, "text": copy_text(s, n, e)}


@router.post("/notes/{note_id}/copied", status_code=204)
def copied(note_id: UUID, p: Principal = permission("note.approve")) -> None:
    with tx(p) as s:
        n, e = get_note(s, p, note_id, "note.approve", lock=True)
        _approved(n)
        n.copied_at = func.now()
        _audit(s, p, e, n, "note.copy")
        if n.origin == "AI" or soap.uses_ai(n.soap):
            features.record(s, s.get(Unit, e.unit_id), "scribe.soap", "copied", n.id, p=p)


# ---------- riwayat dan istilah ----------
@router.get("/patients/{patient_id}/history")
def history(patient_id: UUID, p: Principal = permission("patient.history")) -> dict:
    """Ringkasan kunjungan yang catatannya sudah disetujui. Obat dan diagnosis adalah isi catatan pada tanggal itu,
    bukan daftar obat yang masih diminum."""
    with tx(p) as s:
        x = get_patient(s, p, patient_id, "patient.history")
        rows = s.execute(select(Encounter, Note).join(Note, Note.encounter_id == Encounter.id).where(
            Encounter.patient_id.in_(same_person(s, x.id)), Note.status == "APPROVED")
            .order_by(Encounter.visit_date.desc(), Encounter.created_at.desc()).limit(100)).all()
        audit(s, p, "patient.history", "patient", x.id, facility_id=x.facility_id)
        return items([{
            "encounter_id": e.id, "note_id": n.id, "date": e.visit_date, "unit": s.get(Unit, e.unit_id).name,
            "doctor": s.get(User, n.approved_by).full_name,
            "diagnoses": [" ".join(filter(None, (d["icd10_kode"], d["nama"])))
                          for d in n.soap["assessment"]["diagnosis"]],
            "medications": [" ".join(filter(None, (r["nama_obat"], r["kekuatan"], r["frekuensi"])))
                            for r in n.soap["plan"]["resep"]]} for e, n in rows])


@router.get("/terminology/icd10")
def icd10(p: SignedIn, q: str = "") -> dict:
    q = q.strip().lower()[:100]
    if len(q) < 2:
        return items([])
    cocok = [(k, v) for k, v in _icd10_list().items() if k.lower().startswith(q) or q in v.lower()]
    return items([{"code": k, "name": v} for k, v in sorted(cocok)[:30]])
