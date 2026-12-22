"""Endpoint /api/v1/auth."""
from __future__ import annotations

import hmac
import logging
from datetime import timedelta
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError

from ..api.errors import PREFIX, ApiError, request_info
from ..config import settings
from . import mailer, service
from .service import Principal

log = logging.getLogger(__name__)
# "__Host-" membuat browser menolak cookie yang dipasang subdomain lain atau tanpa Secure.
COOKIE = "__Host-medasst"


def same_origin(request: Request) -> None:
    """Tolak permintaan tulis dari situs lain, termasuk sebelum ada sesi (login, lupa password)."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    origin = request.headers.get("origin")
    if request.headers.get("sec-fetch-site") == "cross-site" or (
            origin is not None and urlsplit(origin).netloc != request.headers.get("host")):
        raise ApiError(403, "CROSS_ORIGIN", "Permintaan dari situs lain ditolak.")


def current(request: Request) -> Principal:
    """Pengguna yang login. Permintaan tulis juga wajib membawa X-CSRF-Token."""
    token = request.cookies.get(COOKIE, "")
    principal = service.authenticate(token)
    if not principal:
        raise ApiError(401, "NOT_AUTHENTICATED", "Silakan masuk lagi.")
    request.state.principal = principal     # dipakai log penolakan akses
    if request.method not in ("GET", "HEAD", "OPTIONS") and not hmac.compare_digest(
            request.headers.get("x-csrf-token", "").encode(), service.csrf_token(token).encode()):
        raise ApiError(403, "CSRF_FAILED", "Sesi halaman ini sudah berubah. Muat ulang halaman.")
    return principal


def database_ready() -> None:
    if not settings.database_url:
        raise ApiError(503, "DATABASE_NOT_READY", "Database belum disiapkan. Jalankan siapkan-database.bat.")


router = APIRouter(prefix=f"{PREFIX}/auth", tags=["auth"], dependencies=[Depends(database_ready), Depends(same_origin)])
User = Annotated[Principal, Depends(current)]
Password = Annotated[str, Field(min_length=1, max_length=1024)]
Email = Annotated[str, Field(min_length=3, max_length=254)]


class LoginIn(BaseModel):
    email: Email
    password: Password


class ForgotIn(BaseModel):
    email: Email


class ResetIn(BaseModel):
    token: Annotated[str, Field(min_length=20, max_length=200)]
    password: Password


class ChangeIn(BaseModel):
    current_password: Password
    new_password: Password


class CodeIn(BaseModel):
    code: Annotated[str, Field(min_length=6, max_length=20)]


def _me(p: Principal, token: str) -> dict:
    return {"user": {"id": p.user_id, "email": p.email, "full_name": p.full_name},
            "organization": {"id": p.organization_id, "name": p.organization},
            "mfa": p.mfa, "platform_admin": p.platform_admin, "memberships": p.memberships,
            "csrf_token": service.csrf_token(token)}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response) -> dict:
    token = service.login(body.email, body.password, request_info().ip, request.headers.get("user-agent", ""))
    response.set_cookie(COOKIE, token, max_age=int(service.SESSION_MAX.total_seconds()), path="/", secure=True,
                        httponly=True, samesite="strict")
    return _me(service.authenticate(token), token)


@router.get("/me")
def me(p: User, request: Request) -> dict:
    return _me(p, request.cookies[COOKIE])


@router.post("/logout", status_code=204)
def logout(p: User, response: Response) -> None:
    service.revoke_session(p, p.session_id)
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")


@router.post("/mfa/enroll")
def mfa_enroll(p: User) -> dict:
    return service.enroll_mfa(p)


@router.post("/mfa/verify")
def mfa_verify(body: CodeIn, p: User, request: Request) -> dict:
    cadangan = service.verify_mfa(p, body.code, request_info().ip)
    token = request.cookies[COOKIE]
    me = _me(service.authenticate(token), token)
    return {**me, "recovery_codes": cadangan} if cadangan else me


@router.get("/sessions")
def sessions(p: User) -> dict:
    return {"items": service.list_sessions(p), "next_cursor": None}


@router.delete("/sessions/{session_id}", status_code=204)
def revoke(session_id: UUID, p: User) -> None:
    service.revoke_session(p, session_id)


def _send_reset(email: str) -> None:
    try:
        token = service.request_reset(email, min_gap=timedelta(minutes=2))
    except OperationalError:
        log.error("Reset password gagal: database tidak bisa dihubungi")
        return
    if token:
        mailer.send_reset(service.normal_email(email), token)


@router.post("/password/forgot", status_code=202)
def forgot(body: ForgotIn, tasks: BackgroundTasks) -> dict:
    """Dikerjakan setelah jawaban terkirim, jadi isi dan lamanya jawaban sama untuk email apa pun."""
    if not settings.smtp_host:
        raise ApiError(503, "EMAIL_NOT_READY", "Pengiriman email belum diatur. Minta tautan ke admin.")
    tasks.add_task(_send_reset, body.email)
    return {"message": "Bila email itu terdaftar, tautan sudah dikirim. Periksa juga folder spam."}


@router.post("/password/reset", status_code=204)
def reset(body: ResetIn) -> None:
    service.redeem_token(body.token, body.password)


@router.post("/password/change", status_code=204)
def change(body: ChangeIn, p: User) -> None:
    if p.mfa == "verify":
        raise ApiError(403, "MFA_REQUIRED", "Selesaikan verifikasi dua langkah dulu.")
    service.change_password(p, body.current_password, body.new_password, request_info().ip)
