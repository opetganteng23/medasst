"""Pengaturan fasilitas, poli, jadwal, templat, dan kosakata (S-05)."""
from __future__ import annotations

from datetime import time
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Request
from pydantic import AfterValidator, BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth.permissions import ORG_ROLES
from ..auth.service import Principal
from ..db.models import ConsentText, DoctorSchedule, Facility, NoteTemplate, Unit, User, UserRole, VocabTerm
from .core import SignedIn, audit, idempotent, items, permission, tx
from .errors import ApiError, not_found

router = APIRouter(tags=["facilities"])
HARI = ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")
CONSENT_AWAL = (
    "Percakapan pemeriksaan ini akan direkam untuk membantu dokter menulis catatan medis. Rekaman diubah menjadi teks, "
    "dan identitas Anda disamarkan sebelum diproses AI. Dokter tetap memeriksa hasilnya. Anda boleh menolak atau "
    "menghentikan rekaman kapan saja, dan pelayanan tetap berjalan seperti biasa.")


def _zone(v: str) -> str:
    try:
        ZoneInfo(v)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise ValueError("zona waktu tidak dikenal") from e
    return v


Name = Annotated[str, Field(min_length=2, max_length=200)]


class FacilityPatch(BaseModel):
    name: Name | None = None
    timezone: Annotated[str, AfterValidator(_zone)] | None = None
    address: Annotated[str, Field(max_length=500)] | None = None
    phone: Annotated[str, Field(max_length=50)] | None = None
    consent_text: Annotated[str, Field(min_length=20, max_length=5000)] | None = None
    audio_days: Annotated[int, Field(ge=1, le=30)] | None = None
    transcript_days: Annotated[int, Field(ge=1, le=365)] | None = None


class UnitIn(BaseModel):
    facility_id: UUID
    name: Name


class UnitPatch(BaseModel):
    name: Name | None = None
    status: Literal["active", "inactive"] | None = None


class ScheduleIn(BaseModel):
    unit_id: UUID
    doctor_id: UUID
    weekday: Annotated[int, Field(ge=1, le=7)]
    starts: time
    ends: time

    @model_validator(mode="after")
    def _urut(self):
        if self.ends <= self.starts:
            raise ValueError("jam selesai harus setelah jam mulai")
        return self


class TemplateIn(BaseModel):
    name: Name
    body: Annotated[str, Field(max_length=10000)]


class TermIn(BaseModel):
    term: Annotated[str, Field(min_length=2, max_length=100)]


def visible_facilities(p: Principal) -> list[UUID] | None:
    """None berarti semua fasilitas organisasi (role tingkat organisasi)."""
    if any(m["facility"] is None and m["role"] in ORG_ROLES for m in p.memberships):
        return None
    return list(p.ctx.facility_ids)


def get_facility(s: Session, p: Principal, facility_id: UUID, izin: str) -> Facility:
    f = s.get(Facility, facility_id)
    if not f:
        raise not_found("Fasilitas")
    p.require(izin, f.id)
    return f


def get_unit(s: Session, p: Principal, unit_id: UUID, izin: str | None = None) -> Unit:
    u = s.get(Unit, unit_id)
    boleh = visible_facilities(p)
    if not u or (boleh is not None and u.facility_id not in boleh):
        raise not_found("Poli")
    if izin:
        p.require(izin, u.facility_id, u.id)
    return u


def current_consent(s: Session, facility_id: UUID) -> tuple[str, str]:
    t = s.scalar(select(ConsentText).where(ConsentText.facility_id == facility_id)
                 .order_by(ConsentText.version.desc()).limit(1))
    return (t.text, str(t.version)) if t else (CONSENT_AWAL, "0")


def unit_doctors(s: Session, unit: Unit) -> list[User]:
    return list(s.scalars(select(User).where(User.status == "active", User.id.in_(
        select(UserRole.user_id).where(
            UserRole.role == "doctor", UserRole.facility_id == unit.facility_id,
            (UserRole.unit_id == unit.id) | UserRole.unit_id.is_(None)))).order_by(User.full_name)))


def _facility(s: Session, f: Facility) -> dict:
    teks, versi = current_consent(s, f.id)
    return {"id": f.id, "name": f.name, "timezone": f.timezone, "address": f.address, "phone": f.phone,
            "status": f.status, "consent_text": teks, "consent_version": versi, "audio_days": f.audio_days,
            "transcript_days": f.transcript_days}


def _unit(s: Session, u: Unit) -> dict:
    jadwal: dict[UUID, list[str]] = {}
    for j in s.scalars(select(DoctorSchedule).where(DoctorSchedule.unit_id == u.id)
                       .order_by(DoctorSchedule.weekday, DoctorSchedule.starts)):
        jadwal.setdefault(j.user_id, []).append(f"{HARI[j.weekday - 1]} {j.starts:%H:%M}-{j.ends:%H:%M}")
    return {"id": u.id, "name": u.name, "status": u.status, "facility_id": u.facility_id,
            "doctors": [{"id": d.id, "full_name": d.full_name, "schedule": ", ".join(jadwal.get(d.id, []))}
                        for d in unit_doctors(s, u)]}


@router.get("/facilities")
def list_facilities(p: SignedIn) -> dict:
    with tx(p) as s:
        boleh = visible_facilities(p)
        q = select(Facility).order_by(Facility.name)
        return items([_facility(s, f) for f in s.scalars(q if boleh is None else q.where(Facility.id.in_(boleh)))])


@router.get("/facilities/{facility_id}")
def read_facility(facility_id: UUID, p: SignedIn) -> dict:
    """Terbuka untuk semua yang bertugas di sini, karena pendaftaran perlu membacakan teks persetujuan."""
    with tx(p) as s:
        f = s.get(Facility, facility_id)
        boleh = visible_facilities(p)
        if not f or (boleh is not None and f.id not in boleh):
            raise not_found("Fasilitas")
        return _facility(s, f)


@router.patch("/facilities/{facility_id}")
def update_facility(facility_id: UUID, body: FacilityPatch, p: Principal = permission("facility.manage")) -> dict:
    with tx(p) as s:
        f = get_facility(s, p, facility_id, "facility.manage")
        s.refresh(f, with_for_update=True)
        baru = body.model_dump(exclude_none=True)
        teks = baru.pop("consent_text", None)
        for k, v in baru.items():
            setattr(f, k, v)
        lama, versi = current_consent(s, f.id)
        if teks and teks.strip() != lama:
            s.add(ConsentText(organization_id=p.organization_id, facility_id=f.id, version=int(versi) + 1,
                              text=teks.strip(), created_by=p.user_id))
            baru["consent_text"] = True
        audit(s, p, "facility.update", "facility", f.id, facility_id=f.id, detail={"fields": sorted(baru)})
        _flush(s, "Nama fasilitas itu sudah dipakai.")
        return _facility(s, f)


def _flush(s: Session, pesan: str) -> None:
    try:
        s.flush()
    except IntegrityError as e:
        raise ApiError(409, "ALREADY_EXISTS", pesan) from e


@router.get("/units")
def list_units(p: SignedIn, facility_id: UUID | None = None) -> dict:
    with tx(p) as s:
        q, boleh = select(Unit).order_by(Unit.name), visible_facilities(p)
        if boleh is not None:
            q = q.where(Unit.facility_id.in_(boleh))
        if facility_id:
            q = q.where(Unit.facility_id == facility_id)
        return items([_unit(s, u) for u in s.scalars(q)])


@router.post("/units", status_code=201)
def create_unit(body: UnitIn, request: Request, p: Principal = permission("facility.manage")) -> dict:
    with tx(p) as s:
        def run():
            f = get_facility(s, p, body.facility_id, "facility.manage")
            u = Unit(organization_id=p.organization_id, facility_id=f.id, name=body.name.strip())
            s.add(u)
            _flush(s, "Nama poli itu sudah dipakai.")
            s.refresh(u)
            audit(s, p, "unit.create", "unit", u.id, facility_id=f.id, unit_id=u.id)
            return _unit(s, u)
        return idempotent(s, p, request, body, run)


@router.patch("/units/{unit_id}")
def update_unit(unit_id: UUID, body: UnitPatch, p: Principal = permission("facility.manage")) -> dict:
    with tx(p) as s:
        u = get_unit(s, p, unit_id, "facility.manage")
        baru = body.model_dump(exclude_none=True)
        for k, v in baru.items():
            setattr(u, k, v)
        _flush(s, "Nama poli itu sudah dipakai.")
        audit(s, p, "unit.update", "unit", u.id, facility_id=u.facility_id, unit_id=u.id,
              detail={"fields": sorted(baru)})
        return _unit(s, u)


# ---------- jadwal ----------
def _schedule(j: DoctorSchedule) -> dict:
    return {"id": j.id, "unit_id": j.unit_id, "doctor_id": j.user_id, "weekday": j.weekday,
            "starts": f"{j.starts:%H:%M}", "ends": f"{j.ends:%H:%M}"}


@router.get("/schedules")
def list_schedules(unit_id: UUID, p: SignedIn) -> dict:
    with tx(p) as s:
        u = get_unit(s, p, unit_id)
        return items([_schedule(j) for j in s.scalars(
            select(DoctorSchedule).where(DoctorSchedule.unit_id == u.id)
            .order_by(DoctorSchedule.weekday, DoctorSchedule.starts))])


@router.post("/schedules", status_code=201)
def create_schedule(body: ScheduleIn, p: Principal = permission("facility.manage")) -> dict:
    with tx(p) as s:
        u = get_unit(s, p, body.unit_id, "facility.manage")
        if body.doctor_id not in {d.id for d in unit_doctors(s, u)}:
            raise ApiError(422, "NOT_A_DOCTOR", "Pengguna itu bukan dokter di poli ini.")
        bentrok = s.scalar(select(DoctorSchedule.id).where(
            DoctorSchedule.user_id == body.doctor_id, DoctorSchedule.weekday == body.weekday,
            DoctorSchedule.starts < body.ends, DoctorSchedule.ends > body.starts).limit(1))
        if bentrok:
            raise ApiError(409, "SCHEDULE_OVERLAP", "Jadwal dokter ini bertabrakan dengan jadwal lain.")
        j = DoctorSchedule(organization_id=p.organization_id, facility_id=u.facility_id, unit_id=u.id,
                           user_id=body.doctor_id, weekday=body.weekday, starts=body.starts, ends=body.ends)
        s.add(j)
        s.flush()
        audit(s, p, "schedule.create", "schedule", j.id, facility_id=u.facility_id, unit_id=u.id)
        return _schedule(j)


@router.delete("/schedules/{schedule_id}", status_code=204)
def delete_schedule(schedule_id: UUID, p: Principal = permission("facility.manage")) -> None:
    with tx(p) as s:
        _delete(s, p, DoctorSchedule, schedule_id, "schedule")


def _delete(s: Session, p: Principal, model, uid: UUID, jenis: str) -> None:
    x = s.get(model, uid)
    if not x:
        raise not_found()
    p.require("facility.manage", x.facility_id)
    audit(s, p, f"{jenis}.delete", jenis, x.id, facility_id=x.facility_id)
    s.delete(x)


# ---------- templat dan kosakata ----------
def _daftar(p: Principal, facility_id: UUID, model, urut) -> dict:
    with tx(p) as s:
        boleh = visible_facilities(p)
        if not s.get(Facility, facility_id) or (boleh is not None and facility_id not in boleh):
            raise not_found("Fasilitas")
        kolom = [c.key for c in model.__table__.columns
                 if c.key not in ("organization_id", "facility_id", "created_at")]
        return items([{k: getattr(x, k) for k in kolom} for x in
                      s.scalars(select(model).where(model.facility_id == facility_id).order_by(urut))])


def _tambah(p: Principal, facility_id: UUID, model, body: BaseModel, jenis: str) -> dict:
    with tx(p) as s:
        f = get_facility(s, p, facility_id, "facility.manage")
        isi = {k: v.strip() for k, v in body.model_dump().items()}
        x = model(organization_id=p.organization_id, facility_id=f.id, **isi)
        s.add(x)
        _flush(s, "Nama itu sudah ada.")
        audit(s, p, f"{jenis}.create", jenis, x.id, facility_id=f.id)
        return {"id": x.id, **isi}


@router.get("/facilities/{facility_id}/note-templates")
def list_templates(facility_id: UUID, p: SignedIn) -> dict:
    return _daftar(p, facility_id, NoteTemplate, NoteTemplate.name)


@router.post("/facilities/{facility_id}/note-templates", status_code=201)
def create_template(facility_id: UUID, body: TemplateIn, p: Principal = permission("facility.manage")) -> dict:
    return _tambah(p, facility_id, NoteTemplate, body, "note_template")


@router.delete("/note-templates/{template_id}", status_code=204)
def delete_template(template_id: UUID, p: Principal = permission("facility.manage")) -> None:
    with tx(p) as s:
        _delete(s, p, NoteTemplate, template_id, "note_template")


@router.get("/facilities/{facility_id}/vocab-terms")
def list_terms(facility_id: UUID, p: SignedIn) -> dict:
    return _daftar(p, facility_id, VocabTerm, VocabTerm.term)


@router.post("/facilities/{facility_id}/vocab-terms", status_code=201)
def create_term(facility_id: UUID, body: TermIn, p: Principal = permission("facility.manage")) -> dict:
    return _tambah(p, facility_id, VocabTerm, body, "vocab_term")


@router.delete("/vocab-terms/{term_id}", status_code=204)
def delete_term(term_id: UUID, p: Principal = permission("facility.manage")) -> None:
    with tx(p) as s:
        _delete(s, p, VocabTerm, term_id, "vocab_term")
