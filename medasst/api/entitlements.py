"""Paket dan hak fitur: untuk pengguna, admin RS (S-05), dan admin aplikasi (S-26)."""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .. import features
from ..auth.service import Principal
from ..db.models import Entitlement, Facility, Organization, Unit, UnitFeature
from .core import Platform, SignedIn, audit, idempotent, items, permission, platform_tx, tx
from .errors import ApiError, not_found
from .facilities import get_facility, get_unit, visible_facilities

router = APIRouter(tags=["features"])
FeatureCode = Literal[tuple(features.CATALOG)]
Reason = Annotated[str, Field(min_length=5, max_length=500)]
_ADMIN = {"organization_admin", "facility_admin"}


class ToggleIn(BaseModel):
    feature: FeatureCode
    enabled: bool


class EntitlementIn(BaseModel):
    feature: FeatureCode
    organization_id: UUID | None = None     # hanya untuk hak seluruh organisasi
    facility_id: UUID | None = None
    unit_id: UUID | None = None
    source: Literal["PLAN", "ADDON", "TRIAL", "PILOT"] = "PLAN"
    quota: Annotated[int, Field(gt=0)] | None = None
    starts_on: date
    ends_on: date
    reason: Reason
    contract_no: Annotated[str, Field(max_length=100)] | None = None

    @model_validator(mode="after")
    def _periksa(self):
        if self.ends_on < self.starts_on:
            raise ValueError("tanggal akhir sebelum tanggal mulai")
        if not (self.organization_id or self.facility_id or self.unit_id):
            raise ValueError("pilih organisasi, fasilitas, atau poli")
        return self


class EntitlementPatch(BaseModel):
    ends_on: date | None = None
    revoked: Literal[True] | None = None
    reason: Reason

    @model_validator(mode="after")
    def _satu(self):
        if (self.ends_on is None) == (self.revoked is None):
            raise ValueError("isi ends_on atau revoked")
        return self


def _always_on(feature: str) -> None:
    if feature in features.ALWAYS_ON:
        raise ApiError(409, "FEATURE_ALWAYS_ON", "Fitur ini selalu ada dan tidak bisa diatur.")


# ---------- pengguna ----------
@router.get("/me/features")
def my_features(p: SignedIn, unit_id: UUID | None = None) -> dict:
    """Fitur yang berlaku. Fitur di luar paket tidak disebut sama sekali."""
    with tx(p) as s:
        if unit_id:
            unit = [get_unit(s, p, unit_id)]
        else:
            q, boleh = select(Unit), visible_facilities(p)
            unit = s.scalars(q if boleh is None else q.where(Unit.facility_id.in_(boleh))).all()
            sendiri = {m["unit"]["id"] for m in p.memberships if m["unit"]}
            luas = {m["facility"]["id"] for m in p.memberships if m["facility"] and not m["unit"]}
            if boleh is not None:
                unit = [u for u in unit if u.id in sendiri or u.facility_id in luas]
        hak: dict[str, Entitlement] = {}
        for u in unit:
            hak |= features.for_unit(s, u)
        tz = dict(s.execute(select(Facility.id, Facility.timezone)).all())
        batas = features.EXPIRING_DAYS if any(m["role"] in _ADMIN for m in p.memberships) else 1
        peringatan = []
        for k, e in hak.items():
            sisa = (e.ends_on - features.today(tz.get(e.facility_id, "Asia/Jakarta"))).days
            if sisa <= batas:
                peringatan.append({"feature": k, "ends_on": e.ends_on, "days_left": sisa})
        return {"features": sorted(features.ALWAYS_ON | set(hak)), "warnings": peringatan}


# ---------- admin RS ----------
def _package(s: Session, f: Facility) -> dict:
    hari_ini = features.today(f.timezone)
    unit = s.scalars(select(Unit).where(Unit.facility_id == f.id, Unit.status == "active").order_by(Unit.name)).all()
    rows = [e for e in s.scalars(select(Entitlement).where(Entitlement.organization_id == f.organization_id))
            if e.facility_id in (None, f.id)]
    mati = {(x.unit_id, x.feature) for x in s.scalars(select(UnitFeature).where(
        UnitFeature.facility_id == f.id, ~UnitFeature.enabled))}
    per_fitur: dict[str, list] = {}
    for u in unit:
        for k, e in features.best([e for e in rows if e.unit_id in (None, u.id)], hari_ini).items():
            per_fitur.setdefault(k, []).append((u, e))
    out = []
    for k, isi in sorted(per_fitur.items()):
        akhir = min((e for _, e in isi), key=lambda e: e.ends_on)      # yang paling dekat habis yang ditampilkan
        out.append({"feature": k, "ends_on": akhir.ends_on, "days_left": (akhir.ends_on - hari_ini).days,
                    "state": features.state(akhir, hari_ini),
                    "units": [{"unit": {"id": u.id, "name": u.name}, "enabled": (u.id, k) not in mati}
                              for u, _ in isi]})
    kuota = {e.id: e for _, e in per_fitur.get(features.QUOTA_FEATURE, [])}.values()
    batas = None if any(e.quota is None for e in kuota) else sum(e.quota for e in kuota)
    return {"features": out, "quota": {"used": sum(features.quota_used(s, e) for e in kuota), "limit": batas}}


@router.get("/facilities/{facility_id}/features")
def facility_features(facility_id: UUID, p: Principal = permission("feature.manage")) -> dict:
    with tx(p) as s:
        return _package(s, get_facility(s, p, facility_id, "feature.manage"))


@router.patch("/units/{unit_id}/features")
def toggle(unit_id: UUID, body: ToggleIn, p: Principal = permission("feature.manage")) -> dict:
    with tx(p) as s:
        u = get_unit(s, p, unit_id, "feature.manage")
        _always_on(body.feature)
        f = s.get(Facility, u.facility_id)
        hak = features.best([e for e in s.scalars(select(Entitlement)) if features.covers(e, u)],
                            features.today(f.timezone))
        if body.feature not in hak:
            raise ApiError(403, "FEATURE_NOT_ENTITLED", "Fitur ini tidak termasuk paket.")
        s.execute(insert(UnitFeature).values(
            organization_id=p.organization_id, facility_id=u.facility_id, unit_id=u.id, feature=body.feature,
            enabled=body.enabled
        ).on_conflict_do_update(constraint="uq_unit_features", set_={"enabled": body.enabled}))
        audit(s, p, "feature.toggle", "unit", u.id, facility_id=u.facility_id, unit_id=u.id, detail=body.model_dump())
        return _package(s, f)


# ---------- admin aplikasi ----------
@router.get("/admin/catalog")
def catalog(p: Platform) -> dict:
    return items([{"feature": k, "name": f.name, "released": f.released, "always_on": k in features.ALWAYS_ON}
                  for k, f in features.CATALOG.items()])


@router.get("/admin/facilities")
def all_facilities(p: Platform) -> dict:
    with platform_tx(p) as s:
        org = {o.id: o.name for o in s.scalars(select(Organization))}
        unit: dict[UUID, list] = {}
        for u in s.scalars(select(Unit).order_by(Unit.name)):
            unit.setdefault(u.facility_id, []).append({"id": u.id, "name": u.name})
        return items([{"id": f.id, "name": f.name, "units": unit.get(f.id, []),
                       "organization": {"id": f.organization_id, "name": org[f.organization_id]}}
                      for f in s.scalars(select(Facility).order_by(Facility.name))])


def _view(s: Session, e: Entitlement) -> dict:
    f = e.facility_id and s.get(Facility, e.facility_id)
    u = e.unit_id and s.get(Unit, e.unit_id)
    hari_ini = features.today(f.timezone if f else "Asia/Jakarta")
    return {"id": e.id, "feature": e.feature, "source": e.source, "quota": e.quota,
            "organization": {"id": e.organization_id, "name": s.get(Organization, e.organization_id).name},
            "facility": f and {"id": f.id, "name": f.name}, "unit": u and {"id": u.id, "name": u.name},
            "starts_on": e.starts_on, "ends_on": e.ends_on, "state": features.state(e, hari_ini),
            "days_left": (e.ends_on - hari_ini).days, "reason": e.reason, "contract_no": e.contract_no}


@router.get("/admin/entitlements")
def list_entitlements(p: Platform, facility_id: UUID | None = None) -> dict:
    with platform_tx(p) as s:
        q = select(Entitlement).order_by(Entitlement.ends_on, Entitlement.created_at)
        return items([_view(s, e) for e in s.scalars(q if not facility_id else q.where(
            Entitlement.facility_id == facility_id))])


@router.post("/admin/entitlements", status_code=201)
def grant(body: EntitlementIn, request: Request, p: Platform) -> dict:
    with platform_tx(p) as s:
        def run():
            _always_on(body.feature)
            if not features.CATALOG[body.feature].released:
                raise ApiError(409, "FEATURE_NOT_RELEASED", "Fitur ini belum selesai dibuat, jadi belum bisa dibuka.")
            u = body.unit_id and s.get(Unit, body.unit_id)
            fid = u.facility_id if u else body.facility_id
            f = fid and s.get(Facility, fid)
            oid = f.organization_id if f else body.organization_id
            if (body.unit_id and not u) or (body.facility_id and body.facility_id != fid) or (fid and not f) \
                    or not s.get(Organization, oid):
                raise not_found("Fasilitas atau poli")
            e = Entitlement(organization_id=oid, facility_id=fid, unit_id=body.unit_id, created_by=p.user_id,
                            **body.model_dump(exclude={"organization_id", "facility_id", "unit_id"}))
            s.add(e)
            s.flush()
            audit(s, p, "entitlement.grant", "entitlement", e.id, organization_id=oid, facility_id=fid,
                  unit_id=body.unit_id, detail={"feature": e.feature, "ends_on": str(e.ends_on), "reason": e.reason})
            return _view(s, e)
        return idempotent(s, p, request, body, run)


@router.patch("/admin/entitlements/{entitlement_id}")
def change(entitlement_id: UUID, body: EntitlementPatch, p: Platform) -> dict:
    with platform_tx(p) as s:
        e = s.scalar(select(Entitlement).where(Entitlement.id == entitlement_id).with_for_update())
        if not e:
            raise not_found("Hak fitur")
        if e.revoked_at:
            raise ApiError(409, "ALREADY_REVOKED", "Hak ini sudah dicabut. Buat hak baru bila perlu.")
        if body.revoked:
            e.revoked_at = func.now()
        elif body.ends_on < e.starts_on:
            raise ApiError(422, "INVALID_PERIOD", "Tanggal akhir sebelum tanggal mulai.")
        else:
            e.ends_on = body.ends_on
        s.flush()
        s.refresh(e)
        audit(s, p, "entitlement.revoke" if body.revoked else "entitlement.extend", "entitlement", e.id,
              organization_id=e.organization_id, facility_id=e.facility_id, unit_id=e.unit_id,
              detail={"feature": e.feature, "ends_on": str(e.ends_on), "reason": body.reason})
        return _view(s, e)

