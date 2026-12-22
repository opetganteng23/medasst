"""Aturan login, sesi, dan tautan password. Tidak bergantung pada FastAPI."""
from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import timedelta
from uuid import UUID

from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.orm import Session

from ..api_errors import ApiError
from ..db.models import AuthSession, Facility, LoginFailure, Organization, PasswordToken, Unit, User, UserRole
from ..db.session import TenantContext, lookup_session, set_local, tenant_session
from . import passwords

# [PROPOSED] Angka berikut belum ditetapkan di MTS.
SESSION_MAX = timedelta(hours=12)       # satu sif
SESSION_IDLE = timedelta(minutes=60)
TOKEN_LIFE = {"invite": timedelta(hours=72), "reset": timedelta(minutes=30)}
FAILURE_WINDOW = timedelta(minutes=15)
# Batas per email dari satu alamat ketat. Batas per email dari semua alamat longgar, supaya orang luar tidak mudah
# mengunci akun dokter. Batas per alamat paling longgar karena satu RS biasanya memakai satu alamat internet.
MAX_EMAIL_IP, MAX_EMAIL, MAX_IP = 5, 20, 50

_SALAH = ("INVALID_CREDENTIALS", "Email atau password salah.")


@dataclass(frozen=True)
class Principal:
    """Pengguna yang sudah login. Semua kode setelah login mengambil organisasi dari sini."""
    session_id: UUID
    user_id: UUID
    organization_id: UUID
    organization: str
    email: str
    full_name: str
    memberships: list[dict] = field(default_factory=list)
    platform_admin: bool = False     # akun admin aplikasi dibuat di B-16

    @property
    def ctx(self) -> TenantContext:
        return TenantContext(self.organization_id)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_token(session_token: str) -> str:
    return _hash("csrf:" + session_token)


def normal_email(email: str) -> str:
    return email.strip().lower()


def _failures(s: Session, email_hash: str, ip: str) -> bool:
    sejak = func.now() - FAILURE_WINDOW
    def jumlah(*syarat):
        return s.scalar(select(func.count()).select_from(LoginFailure).where(LoginFailure.created_at > sejak, *syarat))
    dari_email, dari_ip = LoginFailure.email_hash == email_hash, LoginFailure.ip == ip
    return (jumlah(dari_email, dari_ip) >= MAX_EMAIL_IP or jumlah(dari_email) >= MAX_EMAIL
            or jumlah(dari_ip) >= MAX_IP)


def _open_session(s: Session, user: User, ip: str, user_agent: str) -> str:
    token = secrets.token_urlsafe(32)
    s.add(AuthSession(organization_id=user.organization_id, user_id=user.id, token_hash=_hash(token),
                      expires_at=func.now() + SESSION_MAX, ip=ip, user_agent=user_agent[:300]))
    return token


def login(email: str, password: str, ip: str, user_agent: str, engine: Engine | None = None) -> str:
    """Kembalikan token sesi. Semua kegagalan memberi jawaban yang sama."""
    email = normal_email(email)
    email_hash = _hash(email)
    with lookup_session(engine, login_email=email, login_email_hash=email_hash, login_ip=ip) as s:
        # Percobaan serentak untuk email yang sama diantre, supaya batasnya tidak bisa dilewati bersamaan.
        s.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:e, 0))"), {"e": email_hash})
        if _failures(s, email_hash, ip):
            raise ApiError(429, "TOO_MANY_ATTEMPTS", "Terlalu banyak percobaan. Coba lagi 15 menit lagi.",
                           {"Retry-After": str(int(FAILURE_WINDOW.total_seconds()))})
        user = s.scalar(select(User).where(User.email == email))
        if passwords.verify(user.password_hash if user else None, password) and user.status == "active":
            set_local(s, organization_id=user.organization_id)
            if s.scalar(select(Organization.status)) == "active":
                if passwords.needs_rehash(user.password_hash):
                    user.password_hash = passwords.hash_password(password)
                return _open_session(s, user, ip, user_agent)
        s.add(LoginFailure(email_hash=email_hash, ip=ip))
    raise ApiError(401, *_SALAH)


def _live():
    return (AuthSession.revoked_at.is_(None), AuthSession.expires_at > func.now(),
            AuthSession.last_seen_at > func.now() - SESSION_IDLE)


def authenticate(token: str, engine: Engine | None = None) -> Principal | None:
    if not token:
        return None
    with lookup_session(engine, session_token_hash=_hash(token)) as s:
        sesi = s.scalar(select(AuthSession).where(AuthSession.token_hash == _hash(token), *_live()))
        if not sesi:
            return None
        set_local(s, organization_id=sesi.organization_id, session_token_hash="")
        user = s.get(User, sesi.user_id)
        org = s.get(Organization, sesi.organization_id)
        if user.status != "active" or org.status != "active":
            return None
        s.execute(update(AuthSession).where(
            AuthSession.id == sesi.id, AuthSession.last_seen_at < func.now() - timedelta(minutes=1)
        ).values(last_seen_at=func.now()))
        roles = s.execute(
            select(UserRole.role, UserRole.facility_id, Facility.name, UserRole.unit_id, Unit.name)
            .outerjoin(Facility, Facility.id == UserRole.facility_id).outerjoin(Unit, Unit.id == UserRole.unit_id)
            .where(UserRole.user_id == user.id).order_by(UserRole.created_at))
        return Principal(sesi.id, user.id, org.id, org.name, user.email, user.full_name, [
            {"role": r, "facility": f and {"id": f, "name": fn}, "unit": u and {"id": u, "name": un}}
            for r, f, fn, u, un in roles])


def list_sessions(p: Principal, engine: Engine | None = None) -> list[dict]:
    with tenant_session(p.ctx, engine) as s:
        baris = s.scalars(select(AuthSession).where(AuthSession.user_id == p.user_id, *_live())
                          .order_by(AuthSession.last_seen_at.desc()))
        return [{"id": x.id, "created_at": x.created_at, "last_seen_at": x.last_seen_at, "ip": x.ip,
                 "user_agent": x.user_agent, "current": x.id == p.session_id} for x in baris]


def _revoke(s: Session, user_id: UUID, *syarat) -> int:
    return s.execute(update(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None),
                                               *syarat).values(revoked_at=func.now())).rowcount


def revoke_session(p: Principal, session_id: UUID, engine: Engine | None = None) -> None:
    with tenant_session(p.ctx, engine) as s:
        if not _revoke(s, p.user_id, AuthSession.id == session_id):
            raise ApiError(404, "NOT_FOUND", "Sesi tidak ditemukan.")


def _set_password(s: Session, user: User, password: str) -> None:
    if alasan := passwords.problem(password, user.email):
        raise ApiError(422, "WEAK_PASSWORD", alasan)
    user.password_hash = passwords.hash_password(password)
    # Tautan lama tidak boleh bisa membatalkan password yang baru.
    s.execute(update(PasswordToken).where(PasswordToken.user_id == user.id, PasswordToken.used_at.is_(None))
              .values(used_at=func.now()))


def change_password(p: Principal, current: str, new: str, ip: str, engine: Engine | None = None) -> None:
    email_hash = _hash(p.email)
    with tenant_session(p.ctx, engine) as s:
        set_local(s, login_email_hash=email_hash, login_ip=ip)
        s.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:e, 0))"), {"e": email_hash})
        if _failures(s, email_hash, ip):
            raise ApiError(429, "TOO_MANY_ATTEMPTS", "Terlalu banyak percobaan. Coba lagi 15 menit lagi.")
        user = s.get(User, p.user_id)
        if benar := passwords.verify(user.password_hash, current):
            _set_password(s, user, new)
            _revoke(s, user.id, AuthSession.id != p.session_id)
        else:
            s.add(LoginFailure(email_hash=email_hash, ip=ip))
    if not benar:
        raise ApiError(403, "WRONG_PASSWORD", "Password sekarang salah.")


def issue_token(ctx: TenantContext, user_id: UUID, purpose: str, engine: Engine | None = None) -> str:
    token = secrets.token_urlsafe(32)
    with tenant_session(ctx, engine) as s:
        s.execute(update(PasswordToken).where(PasswordToken.user_id == user_id, PasswordToken.used_at.is_(None))
                  .values(used_at=func.now()))
        s.add(PasswordToken(organization_id=ctx.organization_id, user_id=user_id, purpose=purpose,
                            token_hash=_hash(token), expires_at=func.now() + TOKEN_LIFE[purpose]))
    return token


def request_reset(email: str, engine: Engine | None = None, min_gap: timedelta = timedelta(0)) -> str | None:
    """Token reset, atau None bila emailnya tidak aktif atau baru saja diminta. Pemanggil tidak boleh
    memberi tahu pengguna yang mana."""
    email = normal_email(email)
    with lookup_session(engine, login_email=email) as s:
        user = s.scalar(select(User).where(User.email == email, User.status == "active"))
        if not user:
            return None
        ctx, user_id = TenantContext(user.organization_id), user.id
        set_local(s, organization_id=user.organization_id)
        if s.scalar(select(func.count()).select_from(PasswordToken).where(
                PasswordToken.user_id == user_id, PasswordToken.created_at > func.now() - min_gap)):
            return None
    return issue_token(ctx, user_id, "reset", engine)


def redeem_token(token: str, password: str, engine: Engine | None = None) -> None:
    """Pakai tautan undangan atau reset. Semua sesi lama dicabut."""
    with lookup_session(engine, link_token_hash=_hash(token)) as s:
        t = s.scalar(select(PasswordToken).where(PasswordToken.token_hash == _hash(token)))
        if t:
            set_local(s, organization_id=t.organization_id, link_token_hash="")
            user = s.get(User, t.user_id, with_for_update=True)     # dua pemakaian serentak diantre di sini
            berlaku = s.scalar(select(PasswordToken.id).where(
                PasswordToken.id == t.id, PasswordToken.used_at.is_(None), PasswordToken.expires_at > func.now()))
            if berlaku and user.status == ("invited" if t.purpose == "invite" else "active"):
                _set_password(s, user, password)
                user.status = "active"
                _revoke(s, user.id)
                return
    raise ApiError(400, "INVALID_TOKEN", "Tautan sudah tidak berlaku. Minta tautan baru.")


__all__ = ["Principal", "authenticate", "change_password", "csrf_token", "issue_token", "list_sessions", "login",
           "redeem_token", "request_reset", "revoke_session"]
