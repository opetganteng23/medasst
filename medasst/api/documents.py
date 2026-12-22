"""Surat, resep, cetak SOAP (S-16), dan ekspor data milik klinik."""
from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import features
from ..auth.service import Principal
from ..db.models import Consent, Document, Encounter, Facility, Note, Patient, Triage, Unit, User
from ..export import rx_line, to_text
from .core import audit, idempotent, items, permission, tx
from .encounters import get_encounter
from .errors import ApiError, not_found
from .notes import approved_of
from .patients import active_allergies, allergy_view, one_facility
from .patients import view as patient_view

router = APIRouter(tags=["documents"])
SURAT = {"sick_leave", "referral"}      # bagian fitur docs.letters. Resep dan cetak SOAP selalu ada
JUDUL = {"sick_leave": "Surat Keterangan Sakit", "referral": "Surat Rujukan", "prescription": "Resep",
         "soap": "Catatan Medis"}


class SickLeave(BaseModel):
    starts_on: date
    days: Annotated[int, Field(ge=1, le=30)]


class Referral(BaseModel):
    to: Annotated[str, Field(min_length=2, max_length=200)]
    reason: Annotated[str, Field(min_length=3, max_length=2000)]


class Empty(BaseModel):
    pass


BENTUK = {"sick_leave": SickLeave, "referral": Referral, "prescription": Empty, "soap": Empty}


class DocumentIn(BaseModel):
    kind: Literal["sick_leave", "referral", "prescription", "soap"]
    fields: dict = {}


def _tgl(d: date) -> str:
    return f"{d:%d-%m-%Y}"


def _body(s: Session, e: Encounter, n: Note, kind: str, isi) -> str:
    x, f, zona = s.get(Patient, e.patient_id), s.get(Facility, e.facility_id), features.zone(s, e.facility_id)
    dokter = s.get(User, n.approved_by).full_name
    if kind == "soap":
        return to_text(n.soap, x, dokter, n.approved_at, zona)
    umur = (e.visit_date - x.birth_date).days // 365
    pasien = [f"Nama: {x.full_name}", f"No. RM: {x.mrn}",
              f"Tanggal lahir: {_tgl(x.birth_date)} ({umur} tahun)",
              f"Jenis kelamin: {'Perempuan' if x.sex == 'female' else 'Laki-laki'}"]
    if kind == "sick_leave":
        akhir = isi.starts_on + timedelta(days=isi.days - 1)
        # Diagnosis sengaja tidak ditulis: surat ini dibaca atasan atau sekolah pasien.
        baris = ["Yang bertanda tangan di bawah ini menerangkan bahwa:", "", *pasien, "",
                 f"telah diperiksa pada {_tgl(e.visit_date)} dan perlu beristirahat selama {isi.days} hari, "
                 f"mulai {_tgl(isi.starts_on)} sampai {_tgl(akhir)}."]
    elif kind == "referral":
        dx = [f"- {d['nama']}" + (f" ({d['icd10_kode']})" if d["icd10_kode"] else "")
              for d in n.soap["assessment"]["diagnosis"]]
        obat = [f"- {rx_line(r)}" for r in n.soap["plan"]["resep"]]
        alergi = [f"- {a.substance}" for a in active_allergies(s, x.id)]
        kosong = "- Tidak ada" if x.allergy_status == "none" else "- Belum diketahui"
        baris = [f"Kepada Yth. {isi.to}", "", "Mohon pemeriksaan dan penanganan lebih lanjut untuk:", "", *pasien, "",
                 "Diagnosis:", *(dx or ["- Belum ditegakkan"]), "", "Alergi:", *(alergi or [kosong]), "",
                 "Obat yang diberikan:", *(obat or ["- Tidak ada"]), "", f"Alasan rujukan: {isi.reason}"]
    else:
        if not n.soap["plan"]["resep"]:
            raise ApiError(409, "NO_PRESCRIPTION", "Catatan ini tidak memuat resep.")
        baris = [*pasien, "", *(f"R/ {rx_line(r)}" for r in n.soap["plan"]["resep"])]
    kepala = [f.name, *filter(None, (f.address, f.phone and f"Telp. {f.phone}")), "", JUDUL[kind].upper(), ""]
    return "\n".join([*kepala, *baris, "", f"{_tgl(n.approved_at.astimezone(zona).date())}", dokter])


def _view(s: Session, d: Document) -> dict:
    return {"id": d.id, "kind": d.kind, "title": d.title, "body": d.body, "created_at": d.created_at,
            "created_by": s.get(User, d.created_by).full_name, "encounter_id": d.encounter_id, "note_id": d.note_id}


def _get(s: Session, p: Principal, document_id: UUID) -> tuple[Document, Encounter]:
    d = s.get(Document, document_id)
    if not d:
        raise not_found("Dokumen")
    return d, get_encounter(s, p, d.encounter_id, "document.read")


@router.get("/encounters/{encounter_id}/documents")
def list_documents(encounter_id: UUID, p: Principal = permission("document.read")) -> dict:
    with tx(p) as s:
        e = get_encounter(s, p, encounter_id, "document.read")
        return items([_view(s, d) for d in s.scalars(
            select(Document).where(Document.encounter_id == e.id).order_by(Document.created_at.desc()))])


@router.post("/encounters/{encounter_id}/documents", status_code=201)
def create(encounter_id: UUID, body: DocumentIn, request: Request,
           p: Principal = permission("document.create")) -> dict:
    with tx(p) as s:
        def run():
            e = get_encounter(s, p, encounter_id, "document.create")
            unit = s.get(Unit, e.unit_id)
            if body.kind in SURAT:
                features.require(s, unit, "docs.letters")
            n = approved_of(s, e.id)
            if not n:
                raise ApiError(409, "NOT_APPROVED", "Setujui catatannya dulu sebelum membuat dokumen.")
            try:
                isi = TypeAdapter(BENTUK[body.kind]).validate_python(body.fields)
            except ValidationError as err:
                raise ApiError(422, "VALIDATION_ERROR", "Ada isian yang belum benar.",
                               fields={f"fields.{x['loc'][0]}": x["type"] for x in err.errors()}) from None
            d = Document(organization_id=e.organization_id, facility_id=e.facility_id, note_id=n.id, encounter_id=e.id,
                         kind=body.kind, title=JUDUL[body.kind], body=_body(s, e, n, body.kind, isi),
                         created_by=p.user_id)
            s.add(d)
            s.flush()
            s.refresh(d)
            audit(s, p, "document.create", "document", d.id, facility_id=e.facility_id, unit_id=e.unit_id,
                  detail={"kind": d.kind})
            if d.kind in SURAT:
                features.record(s, unit, "docs.letters", "created", d.id, p=p)
            return _view(s, d)
        return idempotent(s, p, request, body, run)


@router.get("/documents/{document_id}")
def read(document_id: UUID, p: Principal = permission("document.read")) -> dict:
    with tx(p) as s:
        d, e = _get(s, p, document_id)
        audit(s, p, "document.view", "document", d.id, facility_id=e.facility_id, unit_id=e.unit_id)
        return _view(s, d)


@router.post("/documents/{document_id}/printed", status_code=204)
def printed(document_id: UUID, p: Principal = permission("document.read")) -> None:
    """Dipanggil saat tombol cetak atau unduh ditekan."""
    with tx(p) as s:
        d, e = _get(s, p, document_id)
        audit(s, p, "document.print", "document", d.id, facility_id=e.facility_id, unit_id=e.unit_id,
              detail={"kind": d.kind})
        if d.kind in SURAT:
            features.record(s, s.get(Unit, e.unit_id), "docs.letters", "printed", d.id, p=p)


# ---------- ekspor data milik klinik ----------
@router.get("/exports/records")
def export_records(date_from: date, date_to: date, facility_id: UUID | None = None,
                   p: Principal = permission("record.export")) -> Response:
    """Semua rekam medis pada rentang kunjungan. Selalu tersedia, tidak bergantung pada paket."""
    if not date_from <= date_to <= date_from + timedelta(days=366):
        raise ApiError(422, "INVALID_PERIOD", "Pilih rentang paling lama satu tahun.")
    with tx(p) as s:
        fac = one_facility(p, "record.export", facility_id)
        kunjungan = s.scalars(select(Encounter).where(
            Encounter.facility_id == fac, Encounter.visit_date.between(date_from, date_to))
            .order_by(Encounter.visit_date, Encounter.queue_no)).all()
        pasien = {e.patient_id: s.get(Patient, e.patient_id) for e in kunjungan}

        def baris(model, e, kolom, *syarat):
            return [{k: getattr(x, k) for k in kolom} for x in s.scalars(
                select(model).where(model.encounter_id == e.id, *syarat).order_by(model.created_at))]
        isi = {"facility": s.get(Facility, fac).name, "date_from": date_from, "date_to": date_to,
               "patients": [{**patient_view(s, p, x), "allergies": [allergy_view(s, a) for a in
                                                                    active_allergies(s, x.id)]}
                            for x in pasien.values()],
               "encounters": [{
                   "id": e.id, "patient_id": e.patient_id, "visit_date": e.visit_date, "queue_no": e.queue_no,
                   "unit": s.get(Unit, e.unit_id).name, "doctor": s.get(User, e.doctor_id).full_name,
                   "payer": e.payer, "status": e.status,
                   "consents": baris(Consent, e, ("status", "given_by", "relationship", "text_version", "created_at")),
                   "triage": baris(Triage, e, ("data", "confirmed_at")),
                   "notes": baris(Note, e, ("id", "status", "version", "soap", "previous_id", "amend_reason",
                                            "void_reason", "approved_at", "content_hash"),
                                  Note.approved_at.is_not(None)),
                   "documents": baris(Document, e, ("kind", "title", "body", "created_at"))} for e in kunjungan]}
        audit(s, p, "record.export", "facility", fac, facility_id=fac,
              detail={"encounters": len(kunjungan), "date_from": str(date_from), "date_to": str(date_to)})
        data = json.dumps(jsonable_encoder(isi), ensure_ascii=False, indent=1)
    return Response(data, media_type="application/json", headers={
        "Content-Disposition": f'attachment; filename="rekam-medis-{date_from}-{date_to}.json"'})
