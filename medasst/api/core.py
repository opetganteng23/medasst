"""Bagian yang dipakai semua endpoint /api/v1: pemeriksaan izin, transaksi, log audit, halaman, dan idempotensi."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Query, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel
from sqlalchemy import Select, delete, func, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .. import crypto
from ..auth.routes import current, database_ready, same_origin
from ..auth.service import Principal
from ..db.models import AuditLog, IdempotencyKey
from ..db.session import set_local, tenant_session
from .errors import ApiError, request_info

log = logging.getLogger(__name__)
GUARDS = [Depends(database_ready), Depends(same_origin)]


def signed_in(request: Request, p: Annotated[Principal, Depends(current)]) -> Principal:
    """Login lengkap, termasuk MFA bila diwajibkan."""
    if p.mfa != "ok":
        raise ApiError(403, "MFA_REQUIRED", "Selesaikan verifikasi dua langkah dulu.", fields={"mfa": p.mfa})
    return p


def permission(name: str, *, or_platform: bool = False) -> Any:
    """Dependency: pengguna punya izin ini di suatu fasilitas atau unit. Cakupan datanya diperiksa di endpoint.
    `or_platform` juga membolehkan admin aplikasi, untuk data tanpa isi klinis."""
    def check(p: Annotated[Principal, Depends(signed_in)]) -> Principal:
        if not (or_platform and p.platform_admin):
            p.require(name)
        return p
    check.permission = name
    return Depends(check)


def platform_only(p: Annotated[Principal, Depends(signed_in)]) -> Principal:
    if not p.platform_admin:
        raise ApiError(403, "FORBIDDEN", "Hanya untuk admin aplikasi.")
    return p


SignedIn = Annotated[Principal, Depends(signed_in)]
Platform = Annotated[Principal, Depends(platform_only)]


@contextmanager
def tx(p: Principal) -> Iterator[Session]:
    with tenant_session(p.ctx) as s:
        yield s


@contextmanager
def platform_tx(p: Principal) -> Iterator[Session]:
    """Transaksi lintas organisasi. RLS membukanya hanya untuk tabel tanpa isi klinis."""
    if not p.platform_admin:
        raise ApiError(403, "FORBIDDEN", "Hanya untuk admin aplikasi.")
    with tenant_session(p.ctx) as s:
        set_local(s, platform="on")
        yield s


def audit(s: Session, p: Principal, action: str, target_type: str, target_id: UUID | None = None, *,
          facility_id: UUID | None = None, unit_id: UUID | None = None, result: str = "ok",
          detail: dict | None = None, organization_id: UUID | None = None) -> None:
    """Catat kejadian. `detail` hanya untuk kode dan angka, tidak pernah untuk nama pasien atau isi klinis."""
    info = request_info()
    s.add(AuditLog(
        organization_id=organization_id or p.organization_id, facility_id=facility_id, unit_id=unit_id,
        actor_id=p.user_id, actor_name=p.full_name,
        actor_role="platform_admin" if p.platform_admin else ",".join(sorted({m["role"] for m in p.memberships})),
        action=action, target_type=target_type, target_id=target_id, result=result, detail=detail or {},
        ip=info.ip, user_agent=info.user_agent[:300], correlation_id=info.correlation_id))


def audit_denied(request: Request, code: str) -> None:
    """Dipanggil saat permintaan ditolak (403) atau menunjuk data yang tidak terlihat (404), mis. milik RS lain."""
    p = getattr(request.state, "principal", None)
    if not p:
        return
    try:
        target = UUID(str(next(iter(request.path_params.values()))))
    except (StopIteration, ValueError):
        target = None
    fasilitas = {m["facility"]["id"] for m in p.memberships if m["facility"]}
    try:
        with tenant_session(p.ctx) as s:
            audit(s, p, "access.denied", "endpoint", target, result="denied",
                  facility_id=fasilitas.pop() if len(fasilitas) == 1 else None,
                  detail={"code": code, "method": request.method, "path": request.url.path[:300]})
    except SQLAlchemyError as e:
        log.error("Penolakan akses gagal dicatat: %s", type(e).__name__)


# ---------- daftar ----------
Cursor = Annotated[str | None, Query(max_length=300)]
Limit = Annotated[int, Query(ge=1, le=100)]


def page(s: Session, stmt: Select, sort, tiebreak, render: Callable[[Any], dict], cursor: str | None,
         limit: int, descending: bool = True) -> dict:
    """Halaman berdasarkan nilai baris terakhir, jadi baris baru tidak menggeser halaman berikutnya."""
    if cursor:
        try:
            nilai, uid = json.loads(base64.urlsafe_b64decode(cursor))
            batas = (datetime.fromisoformat(nilai) if _is_time(sort) else nilai, UUID(uid))
        except (ValueError, TypeError) as e:
            raise ApiError(400, "INVALID_CURSOR", "Halaman tidak dikenal. Muat ulang daftar.") from e
        kunci = tuple_(sort, tiebreak)
        stmt = stmt.where(kunci < batas if descending else kunci > batas)
    urut = (sort.desc(), tiebreak.desc()) if descending else (sort, tiebreak)
    rows = s.scalars(stmt.order_by(*urut).limit(limit + 1)).all()
    lanjut = None
    if len(rows) > limit:
        rows = rows[:limit]
        nilai = getattr(rows[-1], sort.key)
        lanjut = base64.urlsafe_b64encode(json.dumps(
            [nilai.isoformat() if isinstance(nilai, datetime) else nilai, str(rows[-1].id)]).encode()).decode()
    return {"items": [render(r) for r in rows], "next_cursor": lanjut}


def _is_time(kolom) -> bool:
    return kolom.type.python_type is datetime


def items(rows: list) -> dict:
    return {"items": rows, "next_cursor": None}


# ---------- idempotensi ----------
def idempotent(s: Session, p: Principal, request: Request, body: BaseModel | None, run: Callable[[], Any]) -> Any:
    """Permintaan ulang dengan `Idempotency-Key` yang sama mendapat jawaban pertama, bukan membuat data kedua."""
    key = request.headers.get("idempotency-key")
    if not key:
        return run()
    if len(key) > 200:
        raise ApiError(400, "INVALID_IDEMPOTENCY_KEY", "Idempotency-Key terlalu panjang.")
    isi = body.model_dump_json() if body else ""
    sidik = hashlib.sha256(f"{request.method} {request.url.path}\n{isi}".encode()).hexdigest()
    s.execute(delete(IdempotencyKey).where(IdempotencyKey.user_id == p.user_id,
                                           IdempotencyKey.created_at < func.now() - timedelta(days=1)))
    # Permintaan serentak dengan kunci yang sama menunggu di sini sampai yang pertama selesai.
    baru = s.scalar(insert(IdempotencyKey).values(
        organization_id=p.organization_id, user_id=p.user_id, key=key, fingerprint=sidik
    ).on_conflict_do_nothing(constraint="uq_idempotency_keys").returning(IdempotencyKey.id))
    baris = s.scalar(select(IdempotencyKey).where(IdempotencyKey.user_id == p.user_id, IdempotencyKey.key == key))
    if not baru:
        if baris.fingerprint != sidik:
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "Permintaan ini memakai kunci milik permintaan lain.")
        return json.loads(crypto.decrypt(baris.response, p.organization_id, "idempotency") or "null")
    hasil = jsonable_encoder(run())
    baris.response = crypto.encrypt(json.dumps(hasil), p.organization_id, "idempotency")
    return hasil
