"""Dashboard dan peringatan keamanan (MTS 16.6). Membaca log audit; tidak pernah mengubahnya.

Batas "tidak wajar" di sini [PROPOSED] dan disesuaikan selama pilot. Ini membantu deteksi, bukan pengganti uji
penetrasi.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from . import features
from .db.models import AuditLog, Facility, Organization, SecurityAlert, UsageEvent, User, UserRole
from .db.session import set_local

HARI_TIDUR = 90
_EKSPOR = ("record.export", "audit.export")
_BUKA = ("patient.view", "encounter.view", "patient.history")
_ROLE = ("user.role_add", "user.role_remove", "user.invite")


@dataclass(frozen=True)
class Rule:
    severity: str
    title: str          # {n} = jumlahnya
    threshold: int
    window: timedelta


RULES = {
    "login_failed": Rule("SEV-3", "{n} kali gagal masuk ke satu akun dalam satu jam", 10, timedelta(hours=1)),
    "login_spray": Rule("SEV-2", "Satu alamat jaringan gagal masuk ke {n} akun berbeda dalam satu jam", 5,
                        timedelta(hours=1)),
    "denied": Rule("SEV-3", "{n} akses ditolak untuk satu akun dalam satu jam", 20, timedelta(hours=1)),
    "bulk_export": Rule("SEV-2", "{n} ekspor data oleh satu akun dalam 24 jam", 5, timedelta(days=1)),
    "bulk_print": Rule("SEV-3", "{n} dokumen dicetak satu akun dalam 24 jam", 100, timedelta(days=1)),
    "bulk_view": Rule("SEV-3", "{n} data pasien dibuka satu akun dalam 24 jam", 150, timedelta(days=1)),
    "ai_failures": Rule("SEV-3", "{n} proses AI gagal dalam satu jam", 10, timedelta(hours=1)),
}


# ---------- deteksi (worker) ----------
def scan(s: Session) -> list[SecurityAlert]:
    """Dijalankan worker dengan akses platform. Kembalikan peringatan yang baru muncul."""
    A, n = AuditLog, func.count()
    temuan: list[tuple] = []        # (aturan, organisasi, pelaku, kunci tambahan, jumlah)

    def per_pelaku(rule, hitung, *syarat):
        r = RULES[rule]
        for org, aktor, jumlah in s.execute(
                select(A.organization_id, A.actor_id, hitung).where(
                    A.created_at > func.now() - r.window, A.actor_id.is_not(None), *syarat)
                .group_by(A.organization_id, A.actor_id).having(hitung >= r.threshold)):
            temuan.append((rule, org, aktor, str(aktor), jumlah))
    per_pelaku("login_failed", n, A.action == "auth.login", A.result == "failed")
    per_pelaku("denied", n, A.result == "denied")
    per_pelaku("bulk_export", n, A.action.in_(_EKSPOR), A.result == "ok")
    per_pelaku("bulk_print", n, A.action == "document.print")
    per_pelaku("bulk_view", func.count(func.distinct(A.target_id)), A.action.in_(_BUKA), A.result == "ok")
    akun = func.count(func.distinct(A.actor_id))
    r = RULES["login_spray"]
    for org, ip, jumlah in s.execute(select(A.organization_id, A.ip, akun).where(
            A.created_at > func.now() - r.window, A.action == "auth.login", A.result == "failed", A.ip != "")
            .group_by(A.organization_id, A.ip).having(akun >= r.threshold)):
        temuan.append(("login_spray", org, None, f"{org}:{ip}", jumlah))
    r = RULES["ai_failures"]
    for org, fac, jumlah in s.execute(select(UsageEvent.organization_id, UsageEvent.facility_id, n).where(
            UsageEvent.created_at > func.now() - r.window, UsageEvent.stage == "failed")
            .group_by(UsageEvent.organization_id, UsageEvent.facility_id).having(n >= r.threshold)):
        temuan.append(("ai_failures", org, None, str(fac), jumlah))

    baru, hari = [], features.today("Asia/Jakarta")
    for rule, org, aktor, kunci, jumlah in temuan:
        id_ = s.scalar(insert(SecurityAlert).values(
            organization_id=org, facility_id=UUID(kunci) if rule == "ai_failures" else _facility_of(s, org, aktor),
            rule=rule, key=f"{rule}:{kunci}:{hari}", severity=RULES[rule].severity, actor_id=aktor, count=jumlah)
            .on_conflict_do_nothing(constraint="uq_security_alerts_key").returning(SecurityAlert.id))
        if id_:
            baru.append(s.get(SecurityAlert, id_))
    return baru


def _facility_of(s: Session, org: UUID, aktor: UUID | None) -> UUID | None:
    """RS tempat pelaku bertugas, bila hanya satu."""
    if not aktor:
        return None
    set_local(s, organization_id=org)
    fas = set(s.scalars(select(UserRole.facility_id).where(UserRole.user_id == aktor)))
    return fas.pop() if len(fas) == 1 else None


# ---------- dashboard ----------
def _rows(fac: Facility | None):
    """Kejadian milik satu RS, termasuk login yang pelakunya bertugas di sana."""
    if not fac:
        return []
    rekan = select(UserRole.user_id).where(UserRole.facility_id == fac.id)
    return [or_(AuditLog.facility_id == fac.id, AuditLog.facility_id.is_(None) & AuditLog.actor_id.in_(rekan))]


def alert_view(s: Session, a: SecurityAlert, nama_rs: dict, names: bool = False) -> dict:
    """`names` hanya untuk admin RS. Admin aplikasi melihat jumlahnya, tanpa nama petugas RS."""
    pelaku = s.get(User, a.actor_id) if names and a.actor_id else None
    return {"id": a.id, "at": a.created_at, "severity": a.severity, "rule": a.rule,
            "title": RULES[a.rule].title.format(n=a.count) + (f": {pelaku.full_name}" if pelaku else ""),
            "facility": {"id": a.facility_id, "name": nama_rs.get(a.facility_id, "")} if a.facility_id else None,
            "status": a.status, "note": a.note, "handled_by": a.handled_by_name, "handled_at": a.handled_at}


def alert_scope(fac: Facility):
    """Peringatan tingkat organisasi (tanpa RS) juga tampil, supaya tidak ada yang luput."""
    return or_(SecurityAlert.facility_id == fac.id, SecurityAlert.facility_id.is_(None)) & (
        SecurityAlert.organization_id == fac.organization_id)


def summary(s: Session, mulai: date, sampai: date, *, facility: Facility | None = None) -> dict:
    """`facility=None` untuk admin aplikasi: semua RS. Panggil di dalam transaksi platform."""
    syarat = [*_rows(facility), func.date(func.timezone("Asia/Jakarta", AuditLog.created_at)).between(mulai, sampai)]

    def hitung(*x):
        return s.scalar(select(func.count()).select_from(AuditLog).where(*syarat, *x))
    akun = {"without_mfa": 0, "dormant": 0}
    # Tabel pengguna tidak terbuka lintas organisasi, jadi dihitung per organisasi.
    for org in [facility.organization_id] if facility else s.scalars(select(Organization.id)).all():
        set_local(s, organization_id=org)
        aktif = [User.organization_id == org, User.status == "active"]
        if facility:
            aktif.append(User.id.in_(select(UserRole.user_id).where(UserRole.facility_id == facility.id)))
        akun["without_mfa"] += s.scalar(select(func.count()).select_from(User).where(
            *aktif, User.mfa_enabled_at.is_(None)))
        akun["dormant"] += s.scalar(select(func.count()).select_from(User).where(
            *aktif, func.coalesce(User.last_login_at, User.created_at) < func.now() - timedelta(days=HARI_TIDUR)))
    angka = {"failed_logins": hitung(AuditLog.action == "auth.login", AuditLog.result == "failed"),
             "denied": hitung(AuditLog.result == "denied"), **akun,
             "role_changes": hitung(AuditLog.action.in_(_ROLE)),
             "exports": hitung(AuditLog.action.in_((*_EKSPOR, "report.download"))),
             "prints": hitung(AuditLog.action == "document.print"),
             "patient_views": hitung(AuditLog.action.in_(_BUKA), AuditLog.result == "ok"),
             "feature_changes": hitung(or_(AuditLog.action.startswith("entitlement."),
                                           AuditLog.action == "feature.toggle")),
             "support_access": hitung(AuditLog.actor_role == "platform_admin")}
    nama_rs = dict(s.execute(select(Facility.id, Facility.name)).all())
    q = select(SecurityAlert).where(or_(
        SecurityAlert.status.in_(("new", "checking")),
        func.date(func.timezone("Asia/Jakarta", SecurityAlert.created_at)).between(mulai, sampai)))
    if facility:
        q = q.where(alert_scope(facility))
    alerts = s.scalars(q.order_by(SecurityAlert.created_at.desc()).limit(200)).all()
    return {**angka, "scope": facility.name if facility else "Semua rumah sakit", "from": mulai, "to": sampai,
            "updated_at": datetime.now(UTC),
            "indicators": [{"key": k, "label": LABEL[k], "count": v} for k, v in angka.items()],
            "alerts": [alert_view(s, a, nama_rs, names=facility is not None) for a in alerts]}


LABEL = {
    "failed_logins": "Login gagal", "denied": "Akses ditolak",
    "without_mfa": "Akun aktif tanpa verifikasi dua langkah",
    "dormant": f"Akun aktif yang tidak dipakai lebih dari {HARI_TIDUR} hari",
    "role_changes": "Perubahan role dan undangan",
    "exports": "Ekspor dan unduhan laporan", "prints": "Dokumen dicetak", "patient_views": "Data pasien dibuka",
    "feature_changes": "Perubahan hak fitur", "support_access": "Akses tim Medasst"}
