"""Pasien dan alergi (S-07)."""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from difflib import SequenceMatcher
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import crypto
from ..auth.service import Principal
from ..db.models import Allergy, Counter, Encounter, Patient, User
from .core import Cursor, Limit, audit, idempotent, items, page, permission, tx
from .errors import ApiError, not_found

router = APIRouter(prefix="/patients", tags=["patients"])
GELAR = {"tn", "ny", "nn", "an", "by", "sdr", "sdri", "bapak", "pak", "ibu", "bu", "h", "hj", "dr", "drg", "ir", "st",
         "sh", "se", "spd"}
MIRIP = 0.82        # [PROPOSED] di atas ini dianggap mungkin orang yang sama, bila tanggal lahirnya sama


def _nik(v: str) -> str:
    v = re.sub(r"[ .-]", "", v)
    if v and not re.fullmatch(r"\d{16}", v):
        raise ValueError("NIK harus 16 angka")
    return v


def _lahir(v: date) -> date:
    if not date(1900, 1, 1) <= v <= date.today():
        raise ValueError("tanggal lahir tidak wajar")
    return v


Name = Annotated[str, Field(min_length=2, max_length=200)]
Nik = Annotated[str, Field(max_length=25), AfterValidator(_nik)]
BirthDate = Annotated[date, AfterValidator(_lahir)]
Short = Annotated[str, Field(max_length=300)]


class PatientIn(BaseModel):
    full_name: Name
    birth_date: BirthDate
    sex: Literal["female", "male"]
    nik: Nik | None = None
    phone: Short | None = None
    address: Short | None = None
    mrn: Annotated[str, Field(pattern=r"^[A-Za-z0-9./-]{1,30}$")] | None = None    # nomor dari SIMRS, bila ada
    facility_id: UUID | None = None
    duplicate_confirmed: bool = False


class PatientPatch(BaseModel):
    full_name: Name | None = None
    birth_date: BirthDate | None = None
    sex: Literal["female", "male"] | None = None
    nik: Nik | None = None
    phone: Short | None = None
    address: Short | None = None


class AllergyIn(BaseModel):
    substance: Annotated[str, Field(min_length=2, max_length=200)]
    reaction: Short = ""


class AllergyStatusIn(BaseModel):
    status: Literal["unknown", "none"]


class ReasonIn(BaseModel):
    reason: Annotated[str, Field(min_length=5, max_length=500)]


class MergeIn(ReasonIn):
    into_id: UUID


def name_key(nama: str) -> str:
    huruf = unicodedata.normalize("NFKD", nama).encode("ascii", "ignore").decode().lower()
    kata = re.findall(r"[a-z]+", huruf)
    return " ".join([k for k in kata if k not in GELAR] or kata)


def next_number(s: Session, p: Principal, facility_id: UUID, name: str) -> int:
    return s.scalar(insert(Counter).values(
        organization_id=p.organization_id, facility_id=facility_id, name=name, value=1
    ).on_conflict_do_update(constraint="uq_counters_name", set_={"value": Counter.value + 1}).returning(Counter.value))


def one_facility(p: Principal, izin: str, diminta: UUID | None) -> UUID:
    boleh = [f for f in p.ctx.facility_ids if p.can(izin, f)]
    if diminta:
        if diminta not in boleh:
            raise not_found("Fasilitas")
        return diminta
    if len(boleh) != 1:
        raise ApiError(422, "FACILITY_REQUIRED", "Pilih fasilitasnya dulu.")
    return boleh[0]


def get_patient(s: Session, p: Principal, patient_id: UUID, izin: str, *, lock: bool = False) -> Patient:
    q = select(Patient).where(Patient.id == patient_id)
    x = s.scalar(q.with_for_update() if lock else q)
    if not x:
        raise not_found("Pasien")
    p.require(izin, x.facility_id)
    return x


def summary(x: Patient) -> dict:
    return {"id": x.id, "mrn": x.mrn, "full_name": x.full_name, "birth_date": x.birth_date, "sex": x.sex}


def active_allergies(s: Session, patient_id: UUID) -> list[Allergy]:
    return list(s.scalars(select(Allergy).where(Allergy.patient_id == patient_id, Allergy.voided_at.is_(None))
                          .order_by(Allergy.created_at)))


def allergy_view(s: Session, a: Allergy) -> dict:
    return {"id": a.id, "substance": a.substance, "reaction": a.reaction, "recorded_at": a.created_at,
            "recorded_by": s.get(User, a.recorded_by).full_name}


def view(s: Session, p: Principal, x: Patient) -> dict:
    """Isi mengikuti izin. `allergy_status` kosong berarti tidak boleh melihat, bukan tidak punya alergi."""
    out = {**summary(x), "facility_id": x.facility_id, "merged_into_id": x.merged_into_id,
           "nik_masked": None, "phone": None, "address": None, "allergy_status": None, "allergies": []}
    if p.can("patient.contact", x.facility_id):
        nik = crypto.decrypt(x.nik, x.organization_id, "nik")
        out |= {"nik_masked": nik and "*" * 12 + nik[-4:],
                "phone": crypto.decrypt(x.phone, x.organization_id, "phone"),
                "address": crypto.decrypt(x.address, x.organization_id, "address")}
    if p.can("allergy.read", x.facility_id):
        out |= {"allergy_status": x.allergy_status,
                "allergies": [allergy_view(s, a) for a in active_allergies(s, x.id)]}
    return out


def _set_identity(x: Patient, isi: dict) -> None:
    for k in ("full_name", "birth_date", "sex"):
        if isi.get(k) is not None:
            setattr(x, k, isi[k].strip() if k == "full_name" else isi[k])
    if isi.get("full_name"):
        x.name_key = name_key(x.full_name)
    for k in ("nik", "phone", "address"):
        if isi.get(k) is not None:      # teks kosong menghapus isinya
            setattr(x, k, crypto.encrypt(isi[k].strip(), x.organization_id, k))
    if isi.get("nik") is not None:
        x.nik_index = crypto.blind_index(isi["nik"], x.organization_id, "nik") if isi["nik"] else None


def _candidates(s: Session, facility_id: UUID, body: PatientIn, org: UUID) -> tuple[list[Patient], bool]:
    """Pasien yang mungkin sama, dan apakah NIK-nya persis sama."""
    hidup = select(Patient).where(Patient.facility_id == facility_id, Patient.merged_into_id.is_(None))
    if body.nik:
        sama = s.scalars(hidup.where(Patient.nik_index == crypto.blind_index(body.nik, org, "nik"))).all()
        if sama:
            return list(sama), True
    kunci = name_key(body.full_name)
    return [x for x in s.scalars(hidup.where(Patient.birth_date == body.birth_date))
            if SequenceMatcher(None, x.name_key, kunci).ratio() >= MIRIP
            or set(x.name_key.split()) <= set(kunci.split()) or set(kunci.split()) <= set(x.name_key.split())], False


def _parse_date(q: str) -> date | None:
    for pola in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(q, pola).date()
        except ValueError:
            continue
    return None


@router.get("")
def search(p: Principal = permission("patient.read"), q: Annotated[str, Query(max_length=100)] = "",
           cursor: Cursor = None, limit: Limit = 20) -> dict:
    q = q.strip()
    if len(q) < 2:      # tanpa kata kunci tidak ada daftar seluruh pasien
        return items([])
    fasilitas = [f for f in p.ctx.facility_ids if p.can("patient.read", f)]
    stmt = select(Patient).where(Patient.merged_into_id.is_(None), Patient.facility_id.in_(fasilitas))
    if lahir := _parse_date(q):
        stmt = stmt.where(Patient.birth_date == lahir)
    elif re.fullmatch(r"\d{16}", re.sub(r"[ .-]", "", q)):
        stmt = stmt.where(Patient.nik_index == crypto.blind_index(re.sub(r"[ .-]", "", q), p.organization_id, "nik"))
    else:
        stmt = stmt.where(or_(func.lower(Patient.mrn).startswith(q.lower(), autoescape=True),
                              Patient.name_key.contains(name_key(q), autoescape=True) if name_key(q) else False))
    with tx(p) as s:
        hasil = page(s, stmt, Patient.name_key, Patient.id, lambda x: view(s, p, x), cursor, limit, descending=False)
        audit(s, p, "patient.search", "patient", detail={"count": len(hasil["items"])})
        return hasil


@router.post("", status_code=201)
def create(body: PatientIn, request: Request, p: Principal = permission("patient.write")) -> dict:
    with tx(p) as s:
        def run():
            fac = one_facility(p, "patient.write", body.facility_id)
            # Dua petugas yang mendaftarkan orang yang sama bersamaan diperiksa bergantian.
            s.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"{fac}:{body.birth_date}"})
            mirip, nik_sama = _candidates(s, fac, body, p.organization_id)
            if mirip and (nik_sama or not body.duplicate_confirmed):
                raise ApiError(409, "DUPLICATE_NIK" if nik_sama else "POSSIBLE_DUPLICATE",
                               "NIK ini sudah terdaftar." if nik_sama else "Mungkin pasien ini sudah terdaftar.",
                               fields={"candidates": [view(s, p, x) for x in mirip]})
            x = Patient(organization_id=p.organization_id, facility_id=fac, created_by=p.user_id,
                        mrn=body.mrn or f"{next_number(s, p, fac, 'mrn'):06d}")
            _set_identity(x, body.model_dump())
            s.add(x)
            _flush(s)
            s.refresh(x)
            audit(s, p, "patient.create", "patient", x.id, facility_id=fac,
                  detail={"duplicate_confirmed": body.duplicate_confirmed and bool(mirip)})
            return view(s, p, x)
        return idempotent(s, p, request, body, run)


def _flush(s: Session) -> None:
    try:
        s.flush()
    except IntegrityError as e:
        raise ApiError(409, "ALREADY_EXISTS", "No. RM atau NIK itu sudah dipakai pasien lain.") from e


@router.get("/{patient_id}")
def read(patient_id: UUID, p: Principal = permission("patient.read")) -> dict:
    with tx(p) as s:
        x = get_patient(s, p, patient_id, "patient.read")
        audit(s, p, "patient.view", "patient", x.id, facility_id=x.facility_id)
        return view(s, p, x)


@router.patch("/{patient_id}")
def update(patient_id: UUID, body: PatientPatch, p: Principal = permission("patient.write")) -> dict:
    with tx(p) as s:
        x = _editable(get_patient(s, p, patient_id, "patient.write", lock=True))
        isi = body.model_dump(exclude_none=True)
        _set_identity(x, isi)
        _flush(s)
        audit(s, p, "patient.update", "patient", x.id, facility_id=x.facility_id, detail={"fields": sorted(isi)})
        return view(s, p, x)


def _editable(x: Patient) -> Patient:
    if x.merged_into_id:
        raise ApiError(409, "PATIENT_MERGED", "Data pasien ini sudah digabung ke pasien lain.")
    return x


# ---------- alergi ----------
def add_allergy(s: Session, p: Principal, x: Patient, substance: str, reaction: str) -> Allergy:
    a = Allergy(organization_id=x.organization_id, facility_id=x.facility_id, patient_id=x.id,
                substance=substance.strip(), reaction=reaction.strip(), recorded_by=p.user_id)
    s.add(a)
    x.allergy_status = "present"
    s.flush()
    s.refresh(a)
    return a


@router.get("/{patient_id}/allergies")
def list_allergies(patient_id: UUID, p: Principal = permission("allergy.read")) -> dict:
    with tx(p) as s:
        x = get_patient(s, p, patient_id, "allergy.read")
        return {"status": x.allergy_status, **items([allergy_view(s, a) for a in active_allergies(s, x.id)])}


@router.post("/{patient_id}/allergies", status_code=201)
def create_allergy(patient_id: UUID, body: AllergyIn, p: Principal = permission("allergy.write")) -> dict:
    with tx(p) as s:
        x = _editable(get_patient(s, p, patient_id, "allergy.write", lock=True))
        if any(a.substance.lower() == body.substance.strip().lower() for a in active_allergies(s, x.id)):
            raise ApiError(409, "ALREADY_EXISTS", "Alergi itu sudah tercatat.")
        a = add_allergy(s, p, x, body.substance, body.reaction)
        audit(s, p, "allergy.create", "allergy", a.id, facility_id=x.facility_id)
        return allergy_view(s, a)


@router.put("/{patient_id}/allergy-status")
def set_allergy_status(patient_id: UUID, body: AllergyStatusIn, p: Principal = permission("allergy.write")) -> dict:
    """Mencatat "tidak ada alergi" atau "belum diketahui". Status "ada" muncul sendiri dari daftarnya."""
    with tx(p) as s:
        x = _editable(get_patient(s, p, patient_id, "allergy.write", lock=True))
        if active_allergies(s, x.id):
            raise ApiError(409, "ALLERGY_RECORDED", "Pasien ini punya alergi yang tercatat.")
        x.allergy_status = body.status
        audit(s, p, "allergy.status", "patient", x.id, facility_id=x.facility_id, detail={"status": body.status})
        return view(s, p, x)


@router.post("/{patient_id}/allergies/{allergy_id}/void")
def void_allergy(patient_id: UUID, allergy_id: UUID, body: ReasonIn,
                 p: Principal = permission("allergy.write")) -> dict:
    with tx(p) as s:
        x = _editable(get_patient(s, p, patient_id, "allergy.write", lock=True))
        a = s.get(Allergy, allergy_id)
        if not a or a.patient_id != x.id or a.voided_at:
            raise not_found("Alergi")
        a.voided_at, a.voided_reason = func.now(), body.reason
        s.flush()
        if not active_allergies(s, x.id):
            x.allergy_status = "unknown"        # bukan "tidak ada": itu harus ditanyakan lagi
        audit(s, p, "allergy.void", "allergy", a.id, facility_id=x.facility_id)
        return view(s, p, x)


# ---------- penggabungan ----------
@router.post("/{patient_id}/merge")
def merge(patient_id: UUID, body: MergeIn, p: Principal = permission("patient.merge")) -> dict:
    """Gabungkan pasien ini ke `into_id`. Data asal tidak dihapus, hanya menunjuk ke pasien tujuan."""
    with tx(p) as s:
        if patient_id == body.into_id:
            raise ApiError(422, "SAME_PATIENT", "Pilih dua pasien yang berbeda.")
        # Dikunci dengan urutan tetap, supaya dua penggabungan yang berlawanan tidak saling menunggu.
        x = {i: _editable(get_patient(s, p, i, "patient.merge", lock=True)) for i in sorted((patient_id, body.into_id))}
        asal, tujuan = x[patient_id], x[body.into_id]
        if asal.facility_id != tujuan.facility_id:
            raise not_found("Pasien")
        if asal.nik_index and tujuan.nik_index and asal.nik_index != tujuan.nik_index:
            raise ApiError(409, "NIK_MISMATCH", "NIK kedua pasien berbeda, jadi tidak bisa digabung.")
        if s.scalar(select(Encounter.id).where(Encounter.patient_id == asal.id,
                                               Encounter.status.not_in(("SELESAI", "BATAL"))).limit(1)):
            raise ApiError(409, "ENCOUNTER_OPEN", "Selesaikan dulu kunjungan pasien ini yang masih berjalan.")
        nik = crypto.decrypt(asal.nik, asal.organization_id, "nik")
        asal.merged_into_id, asal.merge_reason, asal.merged_at = tujuan.id, body.reason, func.now()
        s.flush()
        if nik and not tujuan.nik_index:
            _set_identity(tujuan, {"nik": nik})
        ada = {a.substance.lower() for a in active_allergies(s, tujuan.id)}
        for a in active_allergies(s, asal.id):
            if a.substance.lower() not in ada:
                add_allergy(s, p, tujuan, a.substance, a.reaction)
        for lama in s.scalars(select(Patient).where(Patient.merged_into_id == asal.id)):
            lama.merged_into_id = tujuan.id
        s.flush()
        audit(s, p, "patient.merge", "patient", tujuan.id, facility_id=tujuan.facility_id,
              detail={"from": str(asal.id)})
        return view(s, p, tujuan)


def same_person(s: Session, patient_id: UUID) -> list[UUID]:
    """ID pasien ini dan semua data ganda yang sudah digabung ke sini."""
    return [patient_id, *s.scalars(select(Patient.id).where(Patient.merged_into_id == patient_id))]
