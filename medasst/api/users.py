"""Pengguna dan role (S-04)."""
from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import mailer, service
from ..auth.permissions import ORG_ROLES
from ..auth.service import Principal
from ..config import settings
from ..db.models import ROLES, Facility, Unit, User, UserRole
from .core import Cursor, Limit, audit, idempotent, page, permission, tx
from .errors import ApiError, not_found

router = APIRouter(prefix="/users", tags=["users"])
Role = Literal[ROLES]


class RoleIn(BaseModel):
    role: Role
    facility_id: UUID | None = None
    unit_id: UUID | None = None


class UserIn(RoleIn):
    full_name: Annotated[str, Field(min_length=2, max_length=200)]
    email: Annotated[str, Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)]


class UserPatch(BaseModel):
    status: Literal["active", "disabled"] | None = None
    full_name: Annotated[str, Field(min_length=2, max_length=200)] | None = None


def _roles(s: Session, user_id: UUID) -> list[UserRole]:
    return list(s.scalars(select(UserRole).where(UserRole.user_id == user_id).order_by(UserRole.created_at)))


def _view(s: Session, u: User) -> dict:
    def ref(model, uid):
        return uid and {"id": uid, "name": s.get(model, uid).name}
    return {"id": u.id, "full_name": u.full_name, "email": u.email, "status": u.status,
            "mfa": u.mfa_enabled_at is not None, "last_login_at": u.last_login_at,
            "roles": [{"id": r.id, "role": r.role, "facility": ref(Facility, r.facility_id),
                       "unit": ref(Unit, r.unit_id)} for r in _roles(s, u.id)]}


def _manageable(s: Session, p: Principal, user_id: UUID) -> User:
    """Pengguna yang boleh diubah: bukan diri sendiri, dan semua role-nya berada dalam wewenang pelaku."""
    user = s.scalar(select(User).where(User.id == user_id).with_for_update())
    if not user:
        raise not_found("Pengguna")
    if user.id == p.user_id:
        raise ApiError(409, "CANNOT_CHANGE_SELF", "Akunmu sendiri hanya bisa diubah oleh admin lain.")
    if user.platform_admin:
        raise ApiError(403, "FORBIDDEN", "Akun admin aplikasi tidak bisa diubah dari sini.")
    for r in _roles(s, user.id):
        _require_scope(p, r.facility_id)
    return user


def _require_scope(p: Principal, facility_id: UUID | None) -> None:
    if facility_id is not None:
        p.require("user.manage", facility_id)
    elif not any(m["role"] == "organization_admin" for m in p.memberships):
        raise ApiError(403, "FORBIDDEN", "Hanya admin organisasi yang bisa mengatur role tingkat organisasi.")


def _add_role(s: Session, p: Principal, user: User, body: RoleIn) -> UserRole:
    if body.unit_id:
        unit = s.get(Unit, body.unit_id)
        if not unit or body.facility_id not in (None, unit.facility_id):
            raise not_found("Poli")
        body.facility_id = unit.facility_id
    elif body.facility_id and not s.get(Facility, body.facility_id):
        raise not_found("Fasilitas")
    if body.facility_id is None and body.role not in ORG_ROLES:
        tempat = {f for f in p.ctx.facility_ids if p.can("user.manage", f)}
        if len(tempat) != 1:
            raise ApiError(422, "FACILITY_REQUIRED", "Pilih fasilitas atau poli untuk role ini.")
        body.facility_id = tempat.pop()
    _require_scope(p, body.facility_id)
    r = UserRole(organization_id=p.organization_id, user_id=user.id, role=body.role, facility_id=body.facility_id,
                 unit_id=body.unit_id)
    s.add(r)
    try:
        s.flush()
    except IntegrityError as e:
        raise ApiError(409, "ROLE_EXISTS", "Pengguna sudah punya role itu.") from e
    audit(s, p, "user.role_add", "user", user.id, facility_id=r.facility_id, unit_id=r.unit_id,
          detail={"role": r.role})
    return r


@router.get("")
def list_users(p: Principal = permission("user.read"), cursor: Cursor = None, limit: Limit = 50) -> dict:
    with tx(p) as s:
        stmt = select(User)
        if not any(m["facility"] is None for m in p.memberships if m["role"] in ORG_ROLES):
            # Admin fasilitas melihat pengguna yang bertugas di fasilitasnya, dan undangan yang belum punya role.
            stmt = stmt.where(User.id.in_(select(UserRole.user_id).where(
                UserRole.facility_id.in_(p.ctx.facility_ids))))
        return page(s, stmt, User.full_name, User.id, lambda u: _view(s, u), cursor, limit, descending=False)


def _invite(s: Session, user: User, tasks: BackgroundTasks) -> str | None:
    """Kirim lewat email bila sudah diatur. Bila belum, admin menyerahkan tautannya sendiri."""
    token = service.new_token(s, user, "invite")
    if settings.smtp_host:
        tasks.add_task(mailer.send_invite, user.email, token)
        return None
    return mailer.link(token)


@router.post("", status_code=201)
def create_user(body: UserIn, request: Request, tasks: BackgroundTasks,
                p: Principal = permission("user.manage")) -> dict:
    with tx(p) as s:
        def run():
            user = User(organization_id=p.organization_id, email=service.normal_email(body.email),
                        full_name=body.full_name.strip(), status="invited")
            s.add(user)
            try:
                s.flush()
            except IntegrityError as e:
                raise ApiError(409, "EMAIL_TAKEN", "Email itu sudah dipakai.") from e
            audit(s, p, "user.invite", "user", user.id)
            _add_role(s, p, user, body)
            s.refresh(user)
            return {**_view(s, user), "invite_link": _invite(s, user, tasks)}
        return idempotent(s, p, request, body, run)


@router.post("/{user_id}/invite")
def resend_invite(user_id: UUID, tasks: BackgroundTasks, p: Principal = permission("user.manage")) -> dict:
    with tx(p) as s:
        user = _manageable(s, p, user_id)
        if user.status != "invited":
            raise ApiError(409, "ALREADY_ACTIVE", "Pengguna ini sudah pernah masuk.")
        audit(s, p, "user.invite", "user", user.id)
        return {"invite_link": _invite(s, user, tasks)}


@router.patch("/{user_id}")
def update_user(user_id: UUID, body: UserPatch, p: Principal = permission("user.manage")) -> dict:
    with tx(p) as s:
        user = _manageable(s, p, user_id)
        if body.full_name:
            user.full_name = body.full_name.strip()
        if body.status and body.status != user.status:
            if body.status == "active" and not user.password_hash:
                raise ApiError(409, "INVITE_PENDING", "Pengguna belum membuat password dari undangannya.")
            user.status = body.status
            if body.status == "disabled":
                service.end_sessions(s, user)
        audit(s, p, "user.update", "user", user.id, detail=body.model_dump(include={"status"}, exclude_none=True))
        return _view(s, user)


@router.post("/{user_id}/roles", status_code=201)
def add_role(user_id: UUID, body: RoleIn, p: Principal = permission("user.manage")) -> dict:
    with tx(p) as s:
        user = _manageable(s, p, user_id)
        _add_role(s, p, user, body)
        return _view(s, user)


@router.delete("/{user_id}/roles/{role_id}")
def remove_role(user_id: UUID, role_id: UUID, p: Principal = permission("user.manage")) -> dict:
    with tx(p) as s:
        user = _manageable(s, p, user_id)
        r = s.get(UserRole, role_id)
        if not r or r.user_id != user.id:
            raise not_found("Role")
        audit(s, p, "user.role_remove", "user", user.id, facility_id=r.facility_id, unit_id=r.unit_id,
              detail={"role": r.role})
        s.delete(r)
        s.flush()
        return _view(s, user)


@router.post("/{user_id}/mfa/reset", status_code=204)
def reset_mfa(user_id: UUID, p: Principal = permission("user.manage")) -> None:
    with tx(p) as s:
        user = _manageable(s, p, user_id)
        service.reset_mfa(s, user)
        audit(s, p, "user.mfa_reset", "user", user.id)
