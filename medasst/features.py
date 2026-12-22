"""Hak fitur per poli dan pencatatan pemakaiannya (MTS 10.5 dan 12.5).

Fitur dapat dipakai bila keempatnya terpenuhi: sudah dirilis, termasuk paket, dinyalakan untuk poli itu, dan
pengguna punya izinnya. Izin diperiksa terpisah lewat auth/permissions.py.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .api.errors import ApiError
from .auth.service import Principal
from .db.models import Entitlement, Facility, Unit, UnitFeature, UsageEvent


@dataclass(frozen=True)
class Feature:
    name: str
    released: bool
    stages: tuple[tuple[str, str], ...] = ()       # (kode, label) dari hulu ke hilir


CATALOG: dict[str, Feature] = {
    "core.records": Feature("Pasien, kunjungan, dan isian manual", True, (
        ("registered", "Terdaftar"), ("completed", "Selesai"))),
    "core.safety": Feature("Peringatan keselamatan", True, (("shown", "Muncul"), ("resolved", "Diberi alasan"))),
    "core.audit": Feature("Log audit", True),
    "core.export": Feature("Ekspor data klinik", True),
    "scribe.triage": Feature("Triase dengan suara", True, (
        ("recording", "Rekaman"), ("transcript", "Transkrip jadi"), ("draft", "Isian terbentuk"),
        ("confirmed", "Dikonfirmasi perawat"))),
    "scribe.soap": Feature("SOAP otomatis", True, (
        ("consent", "Persetujuan rekam"), ("recording", "Rekaman"), ("transcript", "Transkrip jadi"),
        ("draft", "Draf SOAP"), ("reviewed", "Diperiksa dokter"), ("approved", "Disetujui"),
        ("copied", "Disalin ke SIMRS"))),
    "docs.letters": Feature("Surat sakit dan rujukan", True, (("created", "Dibuat"), ("printed", "Dicetak"))),
    "templates.specialty": Feature("Templat bidang khusus", False),
    "intelligence.timeline": Feature("Timeline pasien", False),
    "analytics.operational": Feature("Analytics operasional", False),
    "workflow.automation": Feature("Tugas dan pengingat otomatis", False),
    "scribe.live": Feature("Transkrip langsung", False),
    "org.multifacility": Feature("Banyak cabang", False),
    "integration.simrs": Feature("Koneksi SIMRS", False),
    "integration.sso": Feature("SSO", False),
}
ALWAYS_ON = {k for k in CATALOG if k.startswith("core.")}
GRACE = timedelta(days=14)          # [PROPOSED] D-9
EXPIRING_DAYS = 30
QUOTA_FEATURE = "scribe.soap"
_URUTAN = ("active", "expiring", "grace")   # status yang masih boleh dipakai


def today(tz: str) -> date:
    return datetime.now(ZoneInfo(tz)).date()


def zone(s: Session, facility_id: UUID | None) -> ZoneInfo:
    return ZoneInfo(s.scalar(select(Facility.timezone).where(Facility.id == facility_id)) or "Asia/Jakarta")


def state(e: Entitlement, hari_ini: date) -> str:
    if e.revoked_at:
        return "revoked"
    if hari_ini < e.starts_on:
        return "scheduled"
    if hari_ini > e.ends_on + GRACE:
        return "expired"
    if hari_ini > e.ends_on:
        return "grace"
    return "expiring" if (e.ends_on - hari_ini).days < EXPIRING_DAYS else "active"


def covers(e: Entitlement, unit: Unit) -> bool:
    return e.facility_id in (None, unit.facility_id) and e.unit_id in (None, unit.id)


def best(rows: list[Entitlement], hari_ini: date) -> dict[str, Entitlement]:
    """Hak yang berlaku untuk tiap fitur. Bila ada beberapa, dipilih yang berakhir paling akhir."""
    out: dict[str, Entitlement] = {}
    for e in rows:
        if state(e, hari_ini) in _URUTAN and CATALOG.get(e.feature, Feature("", False)).released and (
                e.feature not in out or e.ends_on > out[e.feature].ends_on):
            out[e.feature] = e
    return out


def for_unit(s: Session, unit: Unit) -> dict[str, Entitlement]:
    """Fitur berbayar yang berhak dan menyala di poli ini. Fitur `core.*` selalu ada dan tidak lewat sini."""
    tz = s.scalar(select(Facility.timezone).where(Facility.id == unit.facility_id))
    rows = s.scalars(select(Entitlement).where(Entitlement.organization_id == unit.organization_id)).all()
    mati = set(s.scalars(select(UnitFeature.feature).where(UnitFeature.unit_id == unit.id, ~UnitFeature.enabled)))
    return {k: e for k, e in best([e for e in rows if covers(e, unit)], today(tz)).items() if k not in mati}


def require(s: Session, unit: Unit, feature: str) -> None:
    """Tolak bila poli ini tidak berhak. Jawabannya menyebut bahwa isian manual tetap bisa dipakai."""
    if feature in ALWAYS_ON:
        return
    hak = for_unit(s, unit).get(feature)
    if not hak:
        raise ApiError(403, "FEATURE_NOT_ENTITLED", "Fitur ini tidak tersedia di poli ini.", fields={"manual": True})
    if feature == QUOTA_FEATURE and hak.quota is not None and quota_used(s, hak) >= hak.quota:
        raise ApiError(403, "QUOTA_EXCEEDED", "Kuota bulan ini sudah habis. Lanjutkan dengan isian manual.",
                       fields={"manual": True})


def quota_used(s: Session, e: Entitlement) -> int:
    tz = zone(s, e.facility_id)
    awal = datetime.combine(datetime.now(tz).date().replace(day=1), time(), tz)
    q = select(func.count()).select_from(UsageEvent).where(
        UsageEvent.organization_id == e.organization_id, UsageEvent.feature == QUOTA_FEATURE,
        UsageEvent.stage == "recording", UsageEvent.created_at >= awal.astimezone(UTC))
    if e.facility_id:
        q = q.where(UsageEvent.facility_id == e.facility_id)
    if e.unit_id:
        q = q.where(UsageEvent.unit_id == e.unit_id)
    return s.scalar(q)


def record(s: Session, unit: Unit, feature: str, stage: str, source_id: UUID, *, p: Principal | None = None,
           result: str = "ok", error_code: str | None = None, duration_ms: int | None = None,
           value: float | None = None) -> None:
    """Catat satu tahap. Percobaan ulang untuk sumber yang sama tidak menambah hitungan."""
    if stage not in dict(CATALOG[feature].stages) and stage != "failed":
        raise ValueError(f"Tahap {stage} tidak dikenal untuk {feature}")
    s.execute(insert(UsageEvent).values(
        organization_id=unit.organization_id, facility_id=unit.facility_id, unit_id=unit.id, feature=feature,
        stage=stage, event_key=f"{feature}:{stage}:{source_id}", user_id=p and p.user_id,
        role=",".join(sorted({m["role"] for m in p.memberships})) if p else "system", result=result,
        error_code=error_code, duration_ms=duration_ms, value=value,
    ).on_conflict_do_nothing(constraint="uq_usage_events_key"))
