"""Dashboard pemakaian, laporan unduhan, dan dashboard keamanan (S-22, S-25, S-39)."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import features, reports, security, usage
from ..auth.service import Principal
from ..db.models import Facility, Report, SecurityAlert, Unit
from .core import Platform, audit, items, permission, platform_tx, tx
from .errors import ApiError, not_found
from .facilities import get_facility, visible_facilities

router = APIRouter(tags=["insights"])
Hari = Annotated[int, Query(ge=1, le=usage.MAX_HARI)]
MEDIA = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}
UMUR = timedelta(hours=24)


class ReportIn(BaseModel):
    kind: Literal["usage", "security"] = "usage"
    format: Literal["xlsx", "pptx"] = "xlsx"
    facility_id: UUID | None = None         # kosong = semua RS yang boleh dilihat
    unit_id: UUID | None = None
    date_from: date
    date_to: date

    @model_validator(mode="after")
    def _periksa(self):
        if not self.date_from <= self.date_to < self.date_from + timedelta(days=usage.MAX_HARI):
            raise ValueError(f"pilih rentang paling lama {usage.MAX_HARI} hari")
        if self.kind == "security" and self.format != "xlsx":
            raise ValueError("laporan keamanan hanya tersedia sebagai Excel")
        return self


class AlertPatch(BaseModel):
    status: Literal["new", "checking", "resolved", "not_an_issue"]
    note: Annotated[str, Field(max_length=1000)] | None = None


# ---------- pemakaian ----------
def _unit(s: Session, fasilitas: list[Facility], unit_id: UUID | None) -> Unit | None:
    if not unit_id:
        return None
    u = s.get(Unit, unit_id)
    if not u or u.facility_id not in {f.id for f in fasilitas}:
        raise not_found("Poli")
    return u


def _terakhir(f: Facility, days: int) -> tuple[date, date]:
    """Dashboard ikut menghitung hari ini. Laporan tidak, kecuali diminta, supaya bandingannya adil."""
    hari_ini = features.today(f.timezone)
    return hari_ini - timedelta(days=days - 1), hari_ini


def _usage(d: dict, biaya: bool) -> dict:
    k = d["kpi"]
    out = {"updated_at": d["updated_at"], "from": d["from"], "to": d["to"], **k,
           "features": [{x: f[x] for x in ("feature", "name", "count", "users", "stages")} for f in d["features"]],
           "daily": d["daily"], "by_unit": [dict(x) for x in d["by_unit"]], "errors": d["errors"],
           "processing_minutes": d["processing_minutes"], "traffic": d["traffic"], "packages": d["packages"],
           "highlights": d["highlights"], "recommendations": d["recommendations"]}
    if biaya:
        out |= {"cost_usd": d["cost_usd"], "cost_idr": d["cost_idr"], "errors": d["job_errors"], "calls": d["calls"],
                "cost_per_encounter_usd": d["cost_per_encounter_usd"], "by_facility": d["by_facility"]}
        for x in out["by_unit"]:
            x["cost_usd"] = d["cost_by_unit"].get(x["unit"]["id"], 0.0)
            x["cost_idr"] = usage.rupiah(x["cost_usd"])
    return out


@router.get("/facilities/{facility_id}/usage")
def facility_usage(facility_id: UUID, unit_id: UUID | None = None, days: Hari = 30,
                   p: Principal = permission("usage.read")) -> dict:
    with tx(p) as s:
        f = get_facility(s, p, facility_id, "usage.read")
        return _usage(usage.build(s, [f], *_terakhir(f, days), unit=_unit(s, [f], unit_id)), False)


@router.get("/admin/usage")
def admin_usage(p: Platform, facility_id: UUID | None = None, unit_id: UUID | None = None, days: Hari = 30) -> dict:
    with platform_tx(p) as s:
        fasilitas = _platform_facilities(s, facility_id)
        audit(s, p, "usage.view", "facility", facility_id)
        return _usage(usage.build(s, fasilitas, *_terakhir(fasilitas[0], days), unit=_unit(s, fasilitas, unit_id),
                                  developer=True), True)


def _platform_facilities(s: Session, facility_id: UUID | None) -> list[Facility]:
    q = select(Facility).order_by(Facility.name)
    out = list(s.scalars(q.where(Facility.id == facility_id) if facility_id else q))
    if not out:
        raise not_found("Fasilitas")
    return out


# ---------- laporan ----------
def _report_view(r: Report) -> dict:
    return {"id": r.id, "status": "READY", "kind": r.kind, "format": r.format, "filename": r.filename,
            "filters": r.filters, "download_url": f"/api/v1/reports/{r.id}/download", "expires_at": r.expires_at}


@router.post("/reports", status_code=201)
def create_report(body: ReportIn, p: Principal = permission("report.create", or_platform=True)) -> dict:
    """Buat laporan. Isinya hanya angka gabungan, dan berkasnya dihapus setelah 24 jam."""
    if body.date_to > features.today("Asia/Jakarta"):
        raise ApiError(422, "INVALID_PERIOD", "Tanggal akhir belum terjadi.")
    izin = "security.read" if body.kind == "security" else "usage.read"
    if p.platform_admin:
        with platform_tx(p) as s:
            return _create(s, p, body, _platform_facilities(s, body.facility_id), True)
    p.require(izin)
    with tx(p) as s:
        if body.facility_id:
            fasilitas = [get_facility(s, p, body.facility_id, izin)]
            p.require("report.create", body.facility_id)
        else:
            boleh = visible_facilities(p)
            q = select(Facility).order_by(Facility.name)
            fasilitas = [f for f in s.scalars(q if boleh is None else q.where(Facility.id.in_(boleh)))
                         if p.can(izin, f.id) and p.can("report.create", f.id)]
        if not fasilitas:
            raise not_found("Fasilitas")
        return _create(s, p, body, fasilitas, False)


def _create(s: Session, p: Principal, body: ReportIn, fasilitas: list[Facility], developer: bool) -> dict:
    rentang = (body.date_from, body.date_to)
    satu = fasilitas[0] if len(fasilitas) == 1 and (body.facility_id or not developer) else None
    if body.kind == "security":
        if not developer and not satu:
            raise ApiError(422, "FACILITY_REQUIRED", "Pilih rumah sakitnya untuk laporan keamanan.")
        d = security.summary(s, *rentang, facility=satu)
        nama, isi = reports.filename(d, "keamanan", "xlsx"), reports.security_xlsx(d)
    else:
        d = usage.build(s, fasilitas, *rentang, unit=_unit(s, fasilitas, body.unit_id), developer=developer)
        if body.format == "xlsx":
            nama, isi = reports.filename(d, "penggunaan", "xlsx"), reports.usage_xlsx(d)
        else:
            lihat = developer or (satu and p.can("security.read", satu.id))
            aman = security.summary(s, *rentang, facility=satu) if lihat and (satu or developer) else None
            nama, isi = reports.filename(d, "executive-summary", "pptx"), reports.usage_pptx(d, aman)
    r = Report(organization_id=p.organization_id, created_by=p.user_id, kind=body.kind, format=body.format,
               filters=body.model_dump(mode="json", exclude={"kind", "format"}), filename=nama, content=isi,
               expires_at=datetime.now(UTC) + UMUR)
    s.add(r)
    s.flush()
    audit(s, p, "report.create", "report", r.id, facility_id=body.facility_id if not developer else None,
          detail={"kind": r.kind, "format": r.format, **r.filters})
    return _report_view(r)


def _own_report(s: Session, p: Principal, report_id: UUID) -> Report:
    r = s.scalar(select(Report).where(Report.id == report_id, Report.created_by == p.user_id,
                                      Report.organization_id == p.organization_id, Report.expires_at > func.now()))
    if not r:
        raise not_found("Laporan")
    return r


@router.get("/reports/{report_id}")
def read_report(report_id: UUID, p: Principal = permission("report.create", or_platform=True)) -> dict:
    """Hanya untuk pembuatnya."""
    with tx(p) as s:
        return _report_view(_own_report(s, p, report_id))


@router.get("/reports/{report_id}/download")
def download_report(report_id: UUID, p: Principal = permission("report.create", or_platform=True)) -> Response:
    with tx(p) as s:
        r = _own_report(s, p, report_id)
        audit(s, p, "report.download", "report", r.id, detail={"kind": r.kind, "format": r.format})
        return Response(r.content, media_type=MEDIA[r.format],
                        headers={"Content-Disposition": f'attachment; filename="{r.filename}"'})


# ---------- keamanan ----------
@router.get("/facilities/{facility_id}/security")
def facility_security(facility_id: UUID, days: Hari = 30, p: Principal = permission("security.read")) -> dict:
    with tx(p) as s:
        f = get_facility(s, p, facility_id, "security.read")
        return security.summary(s, *_terakhir(f, days), facility=f)


@router.get("/admin/security")
def admin_security(p: Platform, days: Hari = 30) -> dict:
    with platform_tx(p) as s:
        hari_ini = features.today("Asia/Jakarta")
        audit(s, p, "security.view", "platform")
        s.flush()
        return security.summary(s, hari_ini - timedelta(days=days - 1), hari_ini)


@router.get("/security-alerts")
def list_alerts(facility_id: UUID, p: Principal = permission("security.read")) -> dict:
    with tx(p) as s:
        f = get_facility(s, p, facility_id, "security.read")
        return items([security.alert_view(s, a, {f.id: f.name}, True) for a in s.scalars(
            select(SecurityAlert).where(security.alert_scope(f)).order_by(SecurityAlert.created_at.desc())
            .limit(200))])


@router.patch("/security-alerts/{alert_id}")
def update_alert(alert_id: UUID, body: AlertPatch,
                 p: Principal = permission("security.manage", or_platform=True)) -> dict:
    """Menutup peringatan wajib menyebut alasannya."""
    if body.status in ("resolved", "not_an_issue") and len((body.note or "").strip()) < 5:
        raise ApiError(422, "REASON_REQUIRED", "Tulis alasannya sebelum menutup peringatan.")
    with platform_tx(p) if p.platform_admin else tx(p) as s:
        a = s.scalar(select(SecurityAlert).where(SecurityAlert.id == alert_id).with_for_update())
        if not a:
            raise not_found("Peringatan")
        if not p.platform_admin:
            p.require("security.manage", a.facility_id)
        a.status, a.note = body.status, (body.note or "").strip() or a.note
        a.handled_by, a.handled_by_name, a.handled_at = p.user_id, p.full_name, func.now()
        s.flush()
        s.refresh(a)
        audit(s, p, "security.alert_update", "security_alert", a.id, facility_id=a.facility_id,
              detail={"status": a.status}, organization_id=a.organization_id)
        nama = dict(s.execute(select(Facility.id, Facility.name)).all())
        return security.alert_view(s, a, nama, not p.platform_admin)
