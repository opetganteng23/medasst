"""Tabel fondasi: organisasi, fasilitas, unit, pengguna, dan role (MTS 13.3).

`organization_id` ikut di setiap foreign key, supaya baris satu organisasi tidak bisa menunjuk ke organisasi lain
walaupun ada kesalahan di kode aplikasi.
"""
from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Text, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ROLES = ("organization_admin", "facility_admin", "manager", "auditor", "registration", "nurse", "doctor",
         "medical_records", "pharmacist", "lab_radiology", "billing", "other_clinician")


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
                      CheckConstraint(_in("status", ("active", "inactive")), name="ck_facilities_status"))
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))
    name: Mapped[str] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(Text, server_default="Asia/Jakarta")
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
