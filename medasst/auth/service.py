"""Aturan login, sesi, dan tautan password. Tidak bergantung pada FastAPI."""
from __future__ import annotations

import hashlib
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from uuid import UUID

from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.orm import Session

from .. import crypto
from ..api.errors import ApiError, not_found, request_info
from ..db.models import AuditLog, AuthSession, Facility, LoginFailure, Organization, PasswordToken, Unit, User, UserRole
from ..db.session import TenantContext, lookup_session, set_local, tenant_session
from . import mfa, passwords
from .permissions import PRIVILEGED, allows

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
    platform_admin: bool = False
    mfa: str = "ok"         # "verify": kode belum dimasukkan. "enroll": wajib MFA tetapi belum mendaftar

    @property
    def ctx(self) -> TenantContext:
        fasilitas = dict.fromkeys(m["facility"]["id"] for m in self.memberships if m["facility"])
        return TenantContext(self.organization_id, facility_ids=tuple(fasilitas))

    def can(self, permission: str, facility_id: UUID | None = None, unit_id: UUID | None = None) -> bool:
        return allows(self.memberships, permission, facility_id, unit_id)

    def require(self, permission: str, facility_id: UUID | None = None, unit_id: UUID | None = None) -> None:
        if not self.can(permission, facility_id, unit_id):
            raise ApiError(403, "FORBIDDEN", "Akunmu tidak punya izin untuk ini.")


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


def _limit(s: Session, email_hash: str, ip: str) -> None:
    # Percobaan serentak untuk email yang sama diantre, supaya batasnya tidak bisa dilewati bersamaan.
    s.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:e, 0))"), {"e": email_hash})
    if _failures(s, email_hash, ip):
        raise ApiError(429, "TOO_MANY_ATTEMPTS", "Terlalu banyak percobaan. Coba lagi 15 menit lagi.",
                       {"Retry-After": str(int(FAILURE_WINDOW.total_seconds()))})


def _audit(s: Session, user: User, action: str, result: str = "ok") -> None:
    info = request_info()
    s.add(AuditLog(organization_id=user.organization_id, actor_id=user.id, actor_name=user.full_name, actor_role="",
                   action=action, target_type="user", target_id=user.id, result=result, detail={}, ip=info.ip,
                   user_agent=info.user_agent[:300], correlation_id=info.correlation_id))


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
        _limit(s, email_hash, ip)
        user = s.scalar(select(User).where(User.email == email))
        if passwords.verify(user.password_hash if user else None, password) and user.status == "active":
            set_local(s, organization_id=user.organization_id)
            if s.scalar(select(Organization.status)) == "active":
                if passwords.needs_rehash(user.password_hash):
                    user.password_hash = passwords.hash_password(password)
                user.last_login_at = func.now()
                _audit(s, user, "auth.login")
                return _open_session(s, user, ip, user_agent)
        s.add(LoginFailure(email_hash=email_hash, ip=ip))
        if user:
            set_local(s, organization_id=user.organization_id)
            _audit(s, user, "auth.login", "failed")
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
        memberships = [{"role": r, "facility": f and {"id": f, "name": fn}, "unit": u and {"id": u, "name": un}}
                       for r, f, fn, u, un in roles]
        if user.mfa_enabled_at:
            status_mfa = "ok" if sesi.mfa_at else "verify"
        else:
            wajib = user.platform_admin or any(m["role"] in PRIVILEGED for m in memberships)
            status_mfa = "enroll" if wajib else "ok"
        return Principal(sesi.id, user.id, org.id, org.name, user.email, user.full_name, memberships,
                         user.platform_admin, status_mfa)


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
            raise not_found("Sesi")
        _audit(s, s.get(User, p.user_id), "auth.logout" if session_id == p.session_id else "auth.session_revoke")


def _set_password(s: Session, user: User, password: str) -> None:
    if alasan := passwords.problem(password, user.email):
        raise ApiError(422, "WEAK_PASSWORD", alasan)
    user.password_hash = passwords.hash_password(password)
    # Tautan lama tidak boleh bisa membatalkan password yang baru.
    s.execute(update(PasswordToken).where(PasswordToken.user_id == user.id, PasswordToken.used_at.is_(None))
              .values(used_at=func.now()))


@contextmanager
def _guarded(p: Principal, ip: str, action: str, error: ApiError, engine: Engine | None) -> Iterator[tuple]:
    """Periksa rahasia pengguna yang sudah login, dengan batas percobaan yang sama seperti login. Blok mengisi
    `hasil["benar"]`; bila salah, percobaan dicatat dan `error` dilempar setelah catatan tersimpan."""
    email_hash = _hash(p.email)
    hasil = {"benar": False}
    with tenant_session(p.ctx, engine) as s:
        set_local(s, login_email_hash=email_hash, login_ip=ip)
        _limit(s, email_hash, ip)
        user = s.get(User, p.user_id, with_for_update=True)
        yield s, user, hasil
        _audit(s, user, action, "ok" if hasil["benar"] else "failed")
        if not hasil["benar"]:
            s.add(LoginFailure(email_hash=email_hash, ip=ip))
    if not hasil["benar"]:
        raise error


def _wrong_password() -> ApiError:
    return ApiError(403, "WRONG_PASSWORD", "Password salah.")


def confirm_password(p: Principal, password: str, ip: str, engine: Engine | None = None) -> None:
    """Autentikasi ulang untuk tindakan penting, mis. menyetujui catatan."""
    with _guarded(p, ip, "auth.reauthenticate", _wrong_password(), engine) as (_, user, hasil):
        hasil["benar"] = passwords.verify(user.password_hash, password)


def change_password(p: Principal, current: str, new: str, ip: str, engine: Engine | None = None) -> None:
    with _guarded(p, ip, "auth.password_change", _wrong_password(), engine) as (s, user, hasil):
        if passwords.verify(user.password_hash, current):
            _set_password(s, user, new)
            _revoke(s, user.id, AuthSession.id != p.session_id)
            hasil["benar"] = True


def enroll_mfa(p: Principal, engine: Engine | None = None) -> dict:
    """Rahasia baru. Belum berlaku sampai satu kode darinya diverifikasi."""
    with tenant_session(p.ctx, engine) as s:
        user = s.get(User, p.user_id, with_for_update=True)
        if user.mfa_enabled_at:
            raise ApiError(409, "MFA_ALREADY_ENABLED", "Verifikasi dua langkah sudah aktif.")
        secret = mfa.new_secret()
        user.mfa_secret = crypto.encrypt(secret, p.organization_id, "mfa")
        user.mfa_last_step = None
    alamat = mfa.uri(secret, p.email)
    return {"secret": secret, "otpauth_uri": alamat, "qr_svg": mfa.qr_svg(alamat)}


def verify_mfa(p: Principal, code: str, ip: str, engine: Engine | None = None) -> list[str]:
    """Terima kode autentikator atau kode cadangan. Saat pendaftaran, kembalikan kode cadangan yang baru."""
    code = code.strip().lower().replace(" ", "")
    baru: list[str] = []
    salah = ApiError(403, "WRONG_CODE", "Kode salah atau sudah dipakai.")
    with _guarded(p, ip, "auth.mfa_verify", salah, engine) as (s, user, hasil):
        secret = crypto.decrypt(user.mfa_secret, p.organization_id, "mfa")
        langkah = mfa.match(secret, code, user.mfa_last_step) if secret else None
        if langkah:
            user.mfa_last_step = langkah
            hasil["benar"] = True
        elif user.mfa_enabled_at and _hash(code) in user.mfa_recovery:
            user.mfa_recovery = [x for x in user.mfa_recovery if x != _hash(code)]
            hasil["benar"] = True
        if hasil["benar"]:
            if not user.mfa_enabled_at:
                baru = mfa.new_recovery_codes()
                user.mfa_enabled_at, user.mfa_recovery = func.now(), [_hash(x) for x in baru]
                _revoke(s, user.id, AuthSession.id != p.session_id)
            s.execute(update(AuthSession).where(AuthSession.id == p.session_id).values(mfa_at=func.now()))
    return baru


def reset_mfa(s: Session, user: User) -> None:
    """Untuk ponsel yang hilang. Pengguna keluar dari semua perangkat dan mendaftar ulang."""
    user.mfa_secret, user.mfa_enabled_at, user.mfa_last_step, user.mfa_recovery = None, None, None, []
    _revoke(s, user.id)


def new_token(s: Session, user: User, purpose: str) -> str:
    """Tautan sekali pakai. Tautan sebelumnya langsung hangus."""
    token = secrets.token_urlsafe(32)
    s.execute(update(PasswordToken).where(PasswordToken.user_id == user.id, PasswordToken.used_at.is_(None))
              .values(used_at=func.now()))
    s.add(PasswordToken(organization_id=user.organization_id, user_id=user.id, purpose=purpose,
                        token_hash=_hash(token), expires_at=func.now() + TOKEN_LIFE[purpose]))
    return token


def end_sessions(s: Session, user: User) -> None:
    _revoke(s, user.id)


def request_reset(email: str, engine: Engine | None = None, min_gap: timedelta = timedelta(0)) -> str | None:
    """Token reset, atau None bila emailnya tidak aktif atau baru saja diminta. Pemanggil tidak boleh
    memberi tahu pengguna yang mana."""
    email = normal_email(email)
    with lookup_session(engine, login_email=email) as s:
        user = s.scalar(select(User).where(User.email == email, User.status == "active"))
        if not user:
            return None
        set_local(s, organization_id=user.organization_id)
        if s.scalar(select(func.count()).select_from(PasswordToken).where(
                PasswordToken.user_id == user.id, PasswordToken.created_at > func.now() - min_gap)):
            return None
        return new_token(s, user, "reset")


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
                _audit(s, user, f"auth.password_{t.purpose}")
                return
    raise ApiError(400, "INVALID_TOKEN", "Tautan sudah tidak berlaku. Minta tautan baru.")

