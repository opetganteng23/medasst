"""Membaca log aktivitas (S-06)."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, time, timedelta
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query, Response
from sqlalchemy import Select, or_, select

from ..auth.service import Principal
from ..db.models import AuditLog, UserRole
from .core import Cursor, Limit, audit, page, permission, tx
from .facilities import visible_facilities

router = APIRouter(prefix="/audit-logs", tags=["audit"])
WIB = ZoneInfo("Asia/Jakarta")
MAKS_EKSPOR = 10_000


def _pilih(p: Principal, actor_id: UUID | None, action: str | None, result: str | None, mulai: date | None,
           sampai: date | None) -> Select:
    q, boleh = select(AuditLog), visible_facilities(p)
    if boleh is not None:
        # Kejadian tanpa fasilitas (login, percobaan ditolak) hanya terlihat bila pelakunya bertugas di sini.
        rekan = select(UserRole.user_id).where(UserRole.facility_id.in_(boleh))
        q = q.where(or_(AuditLog.facility_id.in_(boleh),
                        AuditLog.facility_id.is_(None) & AuditLog.actor_id.in_(rekan)))
    if actor_id:
        q = q.where(AuditLog.actor_id == actor_id)
    if action:
        q = q.where(AuditLog.action.startswith(action, autoescape=True))
    if result:
        q = q.where(AuditLog.result == result)
    if mulai:
        q = q.where(AuditLog.created_at >= datetime.combine(mulai, time(), WIB))
    if sampai:
        q = q.where(AuditLog.created_at < datetime.combine(sampai + timedelta(days=1), time(), WIB))
    return q


def _view(x: AuditLog) -> dict:
    return {"id": x.id, "at": x.created_at, "actor": x.actor_name, "actor_id": x.actor_id, "role": x.actor_role,
            "action": x.action, "target": f"{x.target_type}:{x.target_id}" if x.target_id else x.target_type,
            "result": x.result, "detail": x.detail, "ip": x.ip, "correlation_id": x.correlation_id}


Action = Annotated[str | None, Query(max_length=60)]
Result = Literal["ok", "denied", "failed"] | None


@router.get("")
def list_logs(p: Principal = permission("audit.read"), actor_id: UUID | None = None, action: Action = None,
              result: Result = None, date_from: date | None = None, date_to: date | None = None,
              cursor: Cursor = None, limit: Limit = 50) -> dict:
    with tx(p) as s:
        q = _pilih(p, actor_id, action, result, date_from, date_to)
        return page(s, q, AuditLog.created_at, AuditLog.id, _view, cursor, limit)


def safe_cell(v) -> str:
    """Isi yang diawali tanda ini akan dijalankan Excel sebagai rumus."""
    teks = "" if v is None else str(v)
    return "'" + teks if teks[:1] in ("=", "+", "-", "@", "\t", "\r") else teks


@router.get("/export")
def export_logs(p: Principal = permission("audit.read"), actor_id: UUID | None = None, action: Action = None,
                result: Result = None, date_from: date | None = None, date_to: date | None = None) -> Response:
    with tx(p) as s:
        q = _pilih(p, actor_id, action, result, date_from, date_to)
        baris = s.scalars(q.order_by(AuditLog.created_at.desc()).limit(MAKS_EKSPOR)).all()
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["waktu", "pelaku", "role", "tindakan", "sasaran", "hasil", "ip", "correlation_id"])
        for x in baris:
            v = _view(x)
            w.writerow([safe_cell(c) for c in (x.created_at.astimezone(WIB).isoformat(), v["actor"], v["role"],
                                               v["action"], v["target"], v["result"], v["ip"], v["correlation_id"])])
        audit(s, p, "audit.export", "audit_log", detail={"rows": len(baris)})
    return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="log-aktivitas.csv"'})
