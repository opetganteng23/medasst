"""Tabel fondasi: organisasi, fasilitas, unit, pengguna, dan role (MTS 13.3).

`organization_id` ikut di setiap foreign key, supaya baris satu organisasi tidak bisa menunjuk ke organisasi lain
walaupun ada kesalahan di kode aplikasi.
"""
from __future__ import annotations

from datetime import date, datetime, time
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ROLES = ("organization_admin", "facility_admin", "manager", "auditor", "registration", "nurse", "doctor",
         "medical_records", "pharmacist", "lab_radiology", "billing", "other_clinician")


def _facility_fk(tabel: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["organization_id", "facility_id"], ["facilities.organization_id", "facilities.id"],
                                name=f"fk_{tabel}_facility")


def _unit_fk(tabel: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["organization_id", "facility_id", "unit_id"],
                                ["units.organization_id", "units.facility_id", "units.id"], name=f"fk_{tabel}_unit")


def _user_fk(tabel: str, kolom: str = "user_id") -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["organization_id", kolom], ["users.organization_id", "users.id"],
                                name=f"fk_{tabel}_{kolom.removesuffix('_id')}")


def _in(kolom: str, nilai: tuple[str, ...]) -> str:
    return f"{kolom} IN ({', '.join(repr(n) for n in nilai)})"


class Base(DeclarativeBase):
    pass


class _Umum:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4, server_default=func.gen_random_uuid())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Organization(_Umum, Base):
    __tablename__ = "organizations"
    __table_args__ = (CheckConstraint(_in("status", ("active", "suspended")), name="ck_organizations_status"),)
    name: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="active")


class Facility(_Umum, Base):
    __tablename__ = "facilities"
    __table_args__ = (UniqueConstraint("organization_id", "id", name="uq_facilities_org_id"),
                      UniqueConstraint("organization_id", "name", name="uq_facilities_org_name"),
                      CheckConstraint("audio_days BETWEEN 1 AND 30", name="ck_facilities_audio_days"),
                      CheckConstraint("transcript_days BETWEEN 1 AND 365", name="ck_facilities_transcript_days"),
                      CheckConstraint(_in("status", ("active", "inactive")), name="ck_facilities_status"))
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))
    name: Mapped[str] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(Text, server_default="Asia/Jakarta")
    address: Mapped[str] = mapped_column(Text, server_default="")
    phone: Mapped[str] = mapped_column(Text, server_default="")
    audio_days: Mapped[int] = mapped_column(server_default="7")            # setelah catatan disetujui (D-6)
    transcript_days: Mapped[int] = mapped_column(server_default="90")
    status: Mapped[str] = mapped_column(Text, server_default="active")


class Unit(_Umum, Base):
    """Poli atau unit layanan."""
    __tablename__ = "units"
    __table_args__ = (
        ForeignKeyConstraint(["organization_id", "facility_id"], ["facilities.organization_id", "facilities.id"],
                             name="fk_units_facility"),
        ForeignKeyConstraint(["organization_id", "facility_id", "parent_id"],
                             ["units.organization_id", "units.facility_id", "units.id"], name="fk_units_parent"),
        UniqueConstraint("organization_id", "facility_id", "id", name="uq_units_scope_id"),
        UniqueConstraint("facility_id", "name", name="uq_units_facility_name"),
        CheckConstraint(_in("status", ("active", "inactive")), name="ck_units_status"))
    organization_id: Mapped[UUID]
    facility_id: Mapped[UUID]
    parent_id: Mapped[UUID | None]
    name: Mapped[str] = mapped_column(Text)
    type: Mapped[str] = mapped_column(Text, server_default="outpatient")
    status: Mapped[str] = mapped_column(Text, server_default="active")


class User(_Umum, Base):
    """`password_hash` kosong sampai pengguna menerima undangan. Login dibuat di B-05."""
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("organization_id", "id", name="uq_users_org_id"),
                      UniqueConstraint("email", name="uq_users_email"),
                      CheckConstraint("email = lower(email)", name="ck_users_email_lower"),
                      CheckConstraint(_in("status", ("invited", "active", "disabled")), name="ck_users_status"))
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))
    email: Mapped[str] = mapped_column(Text)
    full_name: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="invited")
    platform_admin: Mapped[bool] = mapped_column(server_default=false())   # tidak bisa diubah oleh aplikasi
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    mfa_secret: Mapped[str | None] = mapped_column(Text)                   # terenkripsi
    mfa_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    mfa_last_step: Mapped[int | None] = mapped_column(BigInteger)
    mfa_recovery: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))


class UserRole(_Umum, Base):
    """Role berlaku untuk seluruh organisasi, satu fasilitas, atau satu unit."""
    __tablename__ = "user_roles"
    __table_args__ = (
        ForeignKeyConstraint(["organization_id", "user_id"], ["users.organization_id", "users.id"],
                             name="fk_user_roles_user"),
        ForeignKeyConstraint(["organization_id", "facility_id"], ["facilities.organization_id", "facilities.id"],
                             name="fk_user_roles_facility"),
        ForeignKeyConstraint(["organization_id", "facility_id", "unit_id"],
                             ["units.organization_id", "units.facility_id", "units.id"], name="fk_user_roles_unit"),
        UniqueConstraint("user_id", "role", "facility_id", "unit_id", name="uq_user_roles",
                         postgresql_nulls_not_distinct=True),
        CheckConstraint(_in("role", ROLES), name="ck_user_roles_role"),
        CheckConstraint("unit_id IS NULL OR facility_id IS NOT NULL", name="ck_user_roles_unit_scope"),
        CheckConstraint("facility_id IS NOT NULL OR role IN ('organization_admin', 'auditor')",
                        name="ck_user_roles_org_scope"))
    organization_id: Mapped[UUID]
    user_id: Mapped[UUID]
    role: Mapped[str] = mapped_column(Text)
    facility_id: Mapped[UUID | None]
    unit_id: Mapped[UUID | None]


class AuthSession(_Umum, Base):
    """Sesi login. Yang disimpan hanya hash token, jadi isi database tidak bisa dipakai untuk masuk."""
    __tablename__ = "sessions"
    __table_args__ = (
        ForeignKeyConstraint(["organization_id", "user_id"], ["users.organization_id", "users.id"],
                             name="fk_sessions_user"),
        UniqueConstraint("token_hash", name="uq_sessions_token_hash"),
        Index("ix_sessions_user", "user_id"))
    organization_id: Mapped[UUID]
    user_id: Mapped[UUID]
    token_hash: Mapped[str] = mapped_column(Text)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    mfa_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ip: Mapped[str] = mapped_column(Text)
    user_agent: Mapped[str] = mapped_column(Text)


class PasswordToken(_Umum, Base):
    """Tautan sekali pakai untuk menerima undangan atau mengganti password yang lupa."""
    __tablename__ = "password_tokens"
    __table_args__ = (
        ForeignKeyConstraint(["organization_id", "user_id"], ["users.organization_id", "users.id"],
                             name="fk_password_tokens_user"),
        UniqueConstraint("token_hash", name="uq_password_tokens_token_hash"),
        Index("ix_password_tokens_user", "user_id"),
        CheckConstraint(_in("purpose", ("invite", "reset")), name="ck_password_tokens_purpose"))
    organization_id: Mapped[UUID]
    user_id: Mapped[UUID]
    purpose: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginFailure(_Umum, Base):
    """Login gagal, untuk pembatasan percobaan. Belum tentu milik organisasi mana pun, jadi emailnya hanya hash."""
    __tablename__ = "login_failures"
    __table_args__ = (Index("ix_login_failures_email", "email_hash", "created_at"),
                      Index("ix_login_failures_ip", "ip", "created_at"))
    email_hash: Mapped[str] = mapped_column(Text)
    ip: Mapped[str] = mapped_column(Text)


class AuditLog(_Umum, Base):
    """Log aktivitas. Aplikasi hanya bisa menambah dan membaca, tidak bisa mengubah atau menghapus."""
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_org_time", "organization_id", "created_at", "id"),
                      Index("ix_audit_logs_target", "organization_id", "target_id"),
                      CheckConstraint(_in("result", ("ok", "denied", "failed")), name="ck_audit_logs_result"))
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))
    facility_id: Mapped[UUID | None]
    unit_id: Mapped[UUID | None]
    actor_id: Mapped[UUID | None]
    actor_name: Mapped[str] = mapped_column(Text)
    actor_role: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    target_type: Mapped[str] = mapped_column(Text)
    target_id: Mapped[UUID | None]
    result: Mapped[str] = mapped_column(Text)
    detail: Mapped[dict] = mapped_column(JSONB)
    ip: Mapped[str] = mapped_column(Text)
    user_agent: Mapped[str] = mapped_column(Text)
    correlation_id: Mapped[UUID]


class IdempotencyKey(_Umum, Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (
        ForeignKeyConstraint(["organization_id", "user_id"], ["users.organization_id", "users.id"],
                             name="fk_idempotency_keys_user"),
        UniqueConstraint("user_id", "key", name="uq_idempotency_keys"))
    organization_id: Mapped[UUID]
    user_id: Mapped[UUID]
    key: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(Text)
    response: Mapped[str | None] = mapped_column(Text)      # terenkripsi, karena bisa memuat data pasien


class _Fasilitas(_Umum):
    organization_id: Mapped[UUID]
    facility_id: Mapped[UUID]


class ConsentText(_Fasilitas, Base):
    """Teks persetujuan rekaman. Perubahan membuat versi baru, supaya persetujuan lama tetap bisa dibuktikan."""
    __tablename__ = "consent_texts"
    __table_args__ = (_facility_fk("consent_texts"), _user_fk("consent_texts", "created_by"),
                      UniqueConstraint("facility_id", "version", name="uq_consent_texts_version"))
    version: Mapped[int]
    text: Mapped[str] = mapped_column(Text)
    created_by: Mapped[UUID | None]


class DoctorSchedule(_Fasilitas, Base):
    __tablename__ = "doctor_schedules"
    __table_args__ = (_unit_fk("doctor_schedules"), _user_fk("doctor_schedules"),
                      UniqueConstraint("unit_id", "user_id", "weekday", "starts", name="uq_doctor_schedules"),
                      CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_doctor_schedules_weekday"),
                      CheckConstraint("ends > starts", name="ck_doctor_schedules_time"))
    unit_id: Mapped[UUID]
    user_id: Mapped[UUID]
    weekday: Mapped[int]        # 1 = Senin
    starts: Mapped[time]
    ends: Mapped[time]


class NoteTemplate(_Fasilitas, Base):
    """Teks awal untuk catatan manual."""
    __tablename__ = "note_templates"
    __table_args__ = (_facility_fk("note_templates"),
                      UniqueConstraint("facility_id", "name", name="uq_note_templates_name"))
    name: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)


class VocabTerm(_Fasilitas, Base):
    """Istilah atau nama obat yang sering salah dikenali transkripsi."""
    __tablename__ = "vocab_terms"
    __table_args__ = (_facility_fk("vocab_terms"), UniqueConstraint("facility_id", "term", name="uq_vocab_terms_term"))
    term: Mapped[str] = mapped_column(Text)


class Entitlement(_Umum, Base):
    """Hak memakai fitur. Hanya admin aplikasi yang bisa menulis. Tanpa unit berarti semua poli di fasilitas itu,
    tanpa fasilitas berarti seluruh organisasi."""
    __tablename__ = "entitlements"
    __table_args__ = (
        ForeignKeyConstraint(["organization_id"], ["organizations.id"], name="fk_entitlements_organization"),
        _facility_fk("entitlements"), _unit_fk("entitlements"),
        Index("ix_entitlements_org", "organization_id", "feature"),
        CheckConstraint("unit_id IS NULL OR facility_id IS NOT NULL", name="ck_entitlements_unit_scope"),
        CheckConstraint("ends_on >= starts_on", name="ck_entitlements_period"),
        CheckConstraint("quota > 0", name="ck_entitlements_quota"),
        CheckConstraint("feature NOT LIKE 'core.%'", name="ck_entitlements_not_core"),
        CheckConstraint(_in("source", ("PLAN", "ADDON", "TRIAL", "PILOT")), name="ck_entitlements_source"))
    organization_id: Mapped[UUID]
    facility_id: Mapped[UUID | None]
    unit_id: Mapped[UUID | None]
    feature: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    quota: Mapped[int | None]                   # konsultasi AI per bulan; kosong = tanpa batas
    starts_on: Mapped[date]
    ends_on: Mapped[date]                       # hari terakhir yang masih termasuk paket
    reason: Mapped[str] = mapped_column(Text)
    contract_no: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID]                    # admin aplikasi, dari organisasi lain
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UnitFeature(_Fasilitas, Base):
    """Saklar per poli untuk fitur yang sudah menjadi hak. Tanpa baris berarti menyala."""
    __tablename__ = "unit_features"
    __table_args__ = (_unit_fk("unit_features"), UniqueConstraint("unit_id", "feature", name="uq_unit_features"),
                      CheckConstraint("feature NOT LIKE 'core.%'", name="ck_unit_features_not_core"))
    unit_id: Mapped[UUID]
    feature: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool]


class UsageEvent(_Fasilitas, Base):
    """Satu tahap pemakaian fitur. Tanpa data pasien dan isi klinis, jadi aman dilihat admin aplikasi."""
    __tablename__ = "usage_events"
    __table_args__ = (_unit_fk("usage_events"), UniqueConstraint("event_key", name="uq_usage_events_key"),
                      Index("ix_usage_events_time", "facility_id", "created_at"))
    unit_id: Mapped[UUID]
    feature: Mapped[str] = mapped_column(Text)
    stage: Mapped[str] = mapped_column(Text)
    event_key: Mapped[str] = mapped_column(Text)    # tahap yang sama dari data yang sama hanya tercatat sekali
    user_id: Mapped[UUID | None]
    role: Mapped[str] = mapped_column(Text)
    result: Mapped[str] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None]
    value: Mapped[float | None]                     # SOAP disetujui: bagian isian AI yang diubah dokter, 0 sampai 1


# ---------- isi klinis: RLS membatasi per fasilitas (KLINIS di migrations/kebijakan.py) ----------
def _patient_fk(tabel: str, kolom: str = "patient_id") -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["organization_id", "facility_id", kolom],
                                ["patients.organization_id", "patients.facility_id", "patients.id"],
                                name=f"fk_{tabel}_{kolom.removesuffix('_id')}")


class Counter(_Fasilitas, Base):
    """Nomor urut tanpa celah balapan: No. RM per fasilitas, antrean per unit per hari."""
    __tablename__ = "counters"
    __table_args__ = (_facility_fk("counters"), UniqueConstraint("facility_id", "name", name="uq_counters_name"))
    name: Mapped[str] = mapped_column(Text)
    value: Mapped[int]


class Patient(_Fasilitas, Base):
    __tablename__ = "patients"
    __table_args__ = (
        _facility_fk("patients"), _user_fk("patients", "created_by"), _patient_fk("patients", "merged_into_id"),
        UniqueConstraint("organization_id", "facility_id", "id", name="uq_patients_scope_id"),
        UniqueConstraint("facility_id", "mrn", name="uq_patients_mrn"),
        Index("uq_patients_nik", "facility_id", "nik_index", unique=True,
              postgresql_where=text("merged_into_id IS NULL")),
        Index("ix_patients_name", "facility_id", "name_key"),
        Index("ix_patients_birth", "facility_id", "birth_date"),
        CheckConstraint(_in("sex", ("female", "male")), name="ck_patients_sex"),
        CheckConstraint(_in("allergy_status", ("unknown", "none", "present")), name="ck_patients_allergy_status"))
    mrn: Mapped[str] = mapped_column(Text)
    full_name: Mapped[str] = mapped_column(Text)
    # Nama tanpa gelar, tanda baca, dan huruf besar. Kolasi "C" membuat urutannya sama di Windows dan Linux.
    name_key: Mapped[str] = mapped_column(Text(collation="C"))
    birth_date: Mapped[date]
    sex: Mapped[str] = mapped_column(Text)
    nik: Mapped[str | None] = mapped_column(Text)       # terenkripsi, begitu juga telepon dan alamat
    nik_index: Mapped[str | None] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(Text)
    address: Mapped[str | None] = mapped_column(Text)
    allergy_status: Mapped[str] = mapped_column(Text, server_default="unknown")
    merged_into_id: Mapped[UUID | None]
    merge_reason: Mapped[str | None] = mapped_column(Text)
    merged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[UUID]


class Allergy(_Fasilitas, Base):
    __tablename__ = "allergies"
    __table_args__ = (_patient_fk("allergies"), _user_fk("allergies", "recorded_by"),
                      Index("ix_allergies_patient", "patient_id"))
    patient_id: Mapped[UUID]
    substance: Mapped[str] = mapped_column(Text)
    reaction: Mapped[str] = mapped_column(Text)
    recorded_by: Mapped[UUID]
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))     # salah catat, tidak dihapus
    voided_reason: Mapped[str | None] = mapped_column(Text)


ENCOUNTER_STATUS = ("TERDAFTAR", "MENUNGGU_TRIASE", "TRIASE", "MENUNGGU_DOKTER", "KONSULTASI", "MENUNGGU_REVIEW",
                    "SELESAI", "BATAL", "DITUNDA")


def _encounter_fk(tabel: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["organization_id", "facility_id", "encounter_id"],
                                ["encounters.organization_id", "encounters.facility_id", "encounters.id"],
                                name=f"fk_{tabel}_encounter")


class Encounter(_Fasilitas, Base):
    """Kunjungan rawat jalan."""
    __tablename__ = "encounters"
    __table_args__ = (
        _patient_fk("encounters"), _unit_fk("encounters"), _user_fk("encounters", "doctor_id"),
        _user_fk("encounters", "created_by"),
        UniqueConstraint("organization_id", "facility_id", "id", name="uq_encounters_scope_id"),
        UniqueConstraint("unit_id", "visit_date", "queue_no", name="uq_encounters_queue"),
        Index("ix_encounters_patient", "patient_id"),
        CheckConstraint(_in("status", ENCOUNTER_STATUS), name="ck_encounters_status"),
        CheckConstraint("(status = 'DITUNDA') = (held_from IS NOT NULL)", name="ck_encounters_held"))
    patient_id: Mapped[UUID]
    unit_id: Mapped[UUID]
    doctor_id: Mapped[UUID]
    payer: Mapped[str] = mapped_column(Text)
    visit_date: Mapped[date]                            # tanggal di zona waktu fasilitas
    queue_no: Mapped[int]
    status: Mapped[str] = mapped_column(Text, server_default="TERDAFTAR")
    held_from: Mapped[str | None] = mapped_column(Text)  # status sebelum ditunda
    triage_skipped_reason: Mapped[str | None] = mapped_column(Text)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # disalin dari formulir kertas
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[UUID]


class EncounterEvent(_Fasilitas, Base):
    """Riwayat perpindahan status. Hanya bertambah."""
    __tablename__ = "encounter_events"
    __table_args__ = (_encounter_fk("encounter_events"), _user_fk("encounter_events", "actor_id"),
                      Index("ix_encounter_events_encounter", "encounter_id"))
    encounter_id: Mapped[UUID]
    from_status: Mapped[str] = mapped_column(Text)
    to_status: Mapped[str] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    actor_id: Mapped[UUID]


class Consent(_Fasilitas, Base):
    """Persetujuan rekaman. Hanya bertambah: pencabutan adalah baris baru, dan yang terakhir yang berlaku."""
    __tablename__ = "consents"
    __table_args__ = (_encounter_fk("consents"), _user_fk("consents", "recorded_by"),
                      Index("ix_consents_encounter", "encounter_id", "created_at"),
                      CheckConstraint(_in("status", ("granted", "refused", "withdrawn")), name="ck_consents_status"))
    encounter_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(Text)
    given_by: Mapped[str] = mapped_column(Text)
    relationship: Mapped[str] = mapped_column(Text)
    text_version: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)             # teks yang dibacakan saat itu
    recorded_by: Mapped[UUID]


class Triage(_Fasilitas, Base):
    __tablename__ = "triages"
    __table_args__ = (_encounter_fk("triages"), _user_fk("triages", "updated_by"), _user_fk("triages", "confirmed_by"),
                      UniqueConstraint("encounter_id", name="uq_triages_encounter"),
                      CheckConstraint("(confirmed_at IS NULL) = (confirmed_by IS NULL)", name="ck_triages_confirmed"))
    encounter_id: Mapped[UUID]
    data: Mapped[dict] = mapped_column(JSONB)
    updated_by: Mapped[UUID]
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_by: Mapped[UUID | None]


class Note(_Fasilitas, Base):
    """Catatan SOAP. Setelah disetujui, isinya dikunci oleh trigger di database: koreksi selalu menjadi baris baru."""
    __tablename__ = "notes"
    __table_args__ = (
        _encounter_fk("notes"), _user_fk("notes", "created_by"), _user_fk("notes", "approved_by"),
        UniqueConstraint("organization_id", "facility_id", "id", name="uq_notes_scope_id"),
        ForeignKeyConstraint(["organization_id", "facility_id", "previous_id"],
                             ["notes.organization_id", "notes.facility_id", "notes.id"], name="fk_notes_previous"),
        Index("uq_notes_draft", "encounter_id", unique=True, postgresql_where=text("status IN ('DRAFT', 'IN_REVIEW')")),
        Index("uq_notes_approved", "encounter_id", unique=True, postgresql_where=text("status = 'APPROVED'")),
        CheckConstraint(_in("status", ("DRAFT", "IN_REVIEW", "APPROVED", "AMENDED", "VOIDED")), name="ck_notes_status"),
        CheckConstraint(_in("origin", ("AI", "MANUAL")), name="ck_notes_origin"))
    encounter_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(Text, server_default="DRAFT")
    version: Mapped[int] = mapped_column(server_default="1")
    origin: Mapped[str] = mapped_column(Text)
    soap: Mapped[dict] = mapped_column(JSONB)
    ai_soap: Mapped[dict | None] = mapped_column(JSONB)         # keluaran asli AI, tidak pernah disunting
    previous_id: Mapped[UUID | None]
    amend_reason: Mapped[str | None] = mapped_column(Text)
    void_reason: Mapped[str | None] = mapped_column(Text)
    approved_by: Mapped[UUID | None]
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    content_hash: Mapped[str | None] = mapped_column(Text)
    findings: Mapped[list | None] = mapped_column(JSONB)        # hasil pemeriksaan pada saat disetujui
    copied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[UUID]


def _note_fk(tabel: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["organization_id", "facility_id", "note_id"],
                                ["notes.organization_id", "notes.facility_id", "notes.id"], name=f"fk_{tabel}_note")


class NoteRevision(_Fasilitas, Base):
    """Isi catatan setiap kali disimpan. Hanya bertambah."""
    __tablename__ = "note_revisions"
    __table_args__ = (_note_fk("note_revisions"), _user_fk("note_revisions", "author_id"),
                      UniqueConstraint("note_id", "version", name="uq_note_revisions_version"))
    note_id: Mapped[UUID]
    version: Mapped[int]
    soap: Mapped[dict] = mapped_column(JSONB)
    author_id: Mapped[UUID]


class FindingResolution(_Fasilitas, Base):
    """Alasan dokter melanjutkan walau ada temuan keselamatan (D-3). Hanya bertambah."""
    __tablename__ = "finding_resolutions"
    __table_args__ = (_note_fk("finding_resolutions"), _user_fk("finding_resolutions", "resolved_by"),
                      UniqueConstraint("note_id", "finding_id", name="uq_finding_resolutions"))
    note_id: Mapped[UUID]
    finding_id: Mapped[UUID]
    rule: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    resolved_by: Mapped[UUID]


class Document(_Fasilitas, Base):
    """Surat dan resep dari catatan yang sudah disetujui. Hanya bertambah."""
    __tablename__ = "documents"
    __table_args__ = (_note_fk("documents"), _encounter_fk("documents"), _user_fk("documents", "created_by"),
                      Index("ix_documents_encounter", "encounter_id"),
                      CheckConstraint(_in("kind", ("sick_leave", "referral", "prescription", "soap")),
                                      name="ck_documents_kind"))
    note_id: Mapped[UUID]
    encounter_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    created_by: Mapped[UUID]


# ---------- rekaman dan pekerjaan AI ----------
JOB_STATUS = ("QUEUED", "TRANSCRIBING", "AWAITING_SPEAKERS", "DEIDENTIFYING", "EXTRACTING", "DRAFTING", "VALIDATING",
              "READY_FOR_REVIEW", "FAILED", "CANCELLED", "EXPIRED")


def _recording_fk(tabel: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["organization_id", "facility_id", "recording_id"],
                                ["recordings.organization_id", "recordings.facility_id", "recordings.id"],
                                name=f"fk_{tabel}_recording")


class Recording(_Fasilitas, Base):
    """Keterangan rekaman. Audionya sendiri tersimpan terenkripsi di luar database (medasst/audio.py)."""
    __tablename__ = "recordings"
    __table_args__ = (
        _encounter_fk("recordings"), _user_fk("recordings", "created_by"),
        UniqueConstraint("organization_id", "facility_id", "id", name="uq_recordings_scope_id"),
        Index("ix_recordings_encounter", "encounter_id"),
        CheckConstraint(_in("purpose", ("triage", "consultation")), name="ck_recordings_purpose"),
        CheckConstraint(_in("status", ("CREATED", "UPLOADING", "UPLOADED", "VERIFIED", "DELETED")),
                        name="ck_recordings_status"))
    encounter_id: Mapped[UUID]
    purpose: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="CREATED")
    mime: Mapped[str] = mapped_column(Text)
    size: Mapped[int | None]
    chunks: Mapped[int | None]
    checksum: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID]
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Transcript(_Fasilitas, Base):
    __tablename__ = "transcripts"
    __table_args__ = (_recording_fk("transcripts"), _user_fk("transcripts", "confirmed_by"),
                      UniqueConstraint("recording_id", name="uq_transcripts_recording"))
    recording_id: Mapped[UUID]
    segments: Mapped[list] = mapped_column(JSONB)
    suggested_roles: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"))
    confirmed_roles: Mapped[dict | None] = mapped_column(JSONB)     # kosong = SOAP belum boleh dibuat (D-2)
    confirmed_by: Mapped[UUID | None]
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    triage_draft: Mapped[dict | None] = mapped_column(JSONB)
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AiJob(_Fasilitas, Base):
    """Antrean pekerjaan AI. Tanpa isi klinis, jadi worker boleh melihatnya lintas organisasi."""
    __tablename__ = "ai_jobs"
    __table_args__ = (_unit_fk("ai_jobs"), _recording_fk("ai_jobs"), _encounter_fk("ai_jobs"),
                      UniqueConstraint("recording_id", name="uq_ai_jobs_recording"),
                      UniqueConstraint("organization_id", "facility_id", "id", name="uq_ai_jobs_scope_id"),
                      Index("ix_ai_jobs_due", "next_at", postgresql_where=text("next_at IS NOT NULL")),
                      Index("ix_ai_jobs_encounter", "encounter_id"),
                      CheckConstraint(_in("status", JOB_STATUS), name="ck_ai_jobs_status"))
    unit_id: Mapped[UUID]
    encounter_id: Mapped[UUID]
    recording_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(Text, server_default="QUEUED")
    attempts: Mapped[int] = mapped_column(server_default="0")
    # Kapan worker boleh mengambilnya. Selama dikerjakan, ini batas waktunya: bila worker mati, pekerjaan diambil lagi.
    next_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease: Mapped[UUID | None]
    error_code: Mapped[str | None] = mapped_column(Text)
    failed_stage: Mapped[str | None] = mapped_column(Text)
    retryable: Mapped[bool] = mapped_column(server_default=false())
    correlation_id: Mapped[UUID]
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AiCall(_Fasilitas, Base):
    """Metadata satu panggilan AI: model, versi prompt, token, dan biaya. Tanpa isi klinis."""
    __tablename__ = "ai_calls"
    __table_args__ = (
        _unit_fk("ai_calls"),
        ForeignKeyConstraint(["organization_id", "facility_id", "job_id"],
                             ["ai_jobs.organization_id", "ai_jobs.facility_id", "ai_jobs.id"], name="fk_ai_calls_job"),
        Index("ix_ai_calls_time", "facility_id", "created_at"))
    unit_id: Mapped[UUID]
    job_id: Mapped[UUID]
    task: Mapped[str] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    prompt_version: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    duration_ms: Mapped[int]
    audio_seconds: Mapped[float | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    cost_usd: Mapped[float | None]


class EntitlementNotice(_Umum, Base):
    """Pemberitahuan masa paket yang sudah dikirim, supaya tidak terkirim dua kali."""
    __tablename__ = "entitlement_notices"
    __table_args__ = (UniqueConstraint("entitlement_id", "ends_on", "days", name="uq_entitlement_notices"),)
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))
    entitlement_id: Mapped[UUID] = mapped_column(ForeignKey("entitlements.id"))
    ends_on: Mapped[date]
    days: Mapped[int]


# ---------- laporan dan keamanan: tanpa isi klinis ----------
class Report(_Umum, Base):
    """Laporan yang diunduh. Berisi angka gabungan saja, dan dihapus setelah 24 jam."""
    __tablename__ = "reports"
    __table_args__ = (_user_fk("reports", "created_by"),
                      CheckConstraint(_in("kind", ("usage", "security")), name="ck_reports_kind"),
                      CheckConstraint(_in("format", ("xlsx", "pptx")), name="ck_reports_format"))
    organization_id: Mapped[UUID]
    created_by: Mapped[UUID]
    kind: Mapped[str] = mapped_column(Text)
    format: Mapped[str] = mapped_column(Text)
    filters: Mapped[dict] = mapped_column(JSONB)
    filename: Mapped[str] = mapped_column(Text)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SecurityAlert(_Umum, Base):
    __tablename__ = "security_alerts"
    __table_args__ = (
        UniqueConstraint("key", name="uq_security_alerts_key"),
        Index("ix_security_alerts_org", "organization_id", "created_at"),
        CheckConstraint(_in("severity", ("SEV-1", "SEV-2", "SEV-3", "SEV-4")), name="ck_security_alerts_severity"),
        CheckConstraint(_in("status", ("new", "checking", "resolved", "not_an_issue")),
                        name="ck_security_alerts_status"))
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))
    facility_id: Mapped[UUID | None]
    rule: Mapped[str] = mapped_column(Text)
    key: Mapped[str] = mapped_column(Text)          # kejadian yang sama pada hari yang sama hanya satu peringatan
    severity: Mapped[str] = mapped_column(Text)
    actor_id: Mapped[UUID | None]
    count: Mapped[int]
    status: Mapped[str] = mapped_column(Text, server_default="new")
    note: Mapped[str | None] = mapped_column(Text)
    handled_by: Mapped[UUID | None]
    handled_by_name: Mapped[str | None] = mapped_column(Text)
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
