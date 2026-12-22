"""Fondasi tenant: organisasi, fasilitas, unit, pengguna, role, dan Row-Level Security."""
# ruff: noqa: E501, E128  (dibuat Alembic)
import sqlalchemy as sa
from alembic import op

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None

_ORG = "NULLIF(current_setting('app.organization_id', true), '')::uuid"
_FAC = "NULLIF(current_setting('app.facility_id', true), '')::uuid"
# Tanpa fasilitas di konteks berarti pekerjaan tingkat organisasi. Ini hanya untuk tabel pengaturan di bawah.
# Tabel pasien dan klinis nanti wajib memakai fasilitas tanpa pengecualian ini.
_FASILITAS_COCOK = f"({_FAC} IS NULL OR facility_id = {_FAC})"

# tabel -> (izin aplikasi, baris yang terlihat, baris yang boleh ditulis)
KEBIJAKAN = {
    "organizations": ("SELECT", f"id = {_ORG}", f"id = {_ORG}"),
    "facilities": ("SELECT, INSERT, UPDATE", *2 * (
        f"organization_id = {_ORG} AND ({_FAC} IS NULL OR id = {_FAC})",)),
    "units": ("SELECT, INSERT, UPDATE", *2 * (f"organization_id = {_ORG} AND {_FASILITAS_COCOK}",)),
    "users": ("SELECT, INSERT, UPDATE", *2 * (f"organization_id = {_ORG}",)),
    # Admin fasilitas melihat role tingkat organisasi, tetapi tidak bisa memberikannya.
    "user_roles": ("SELECT, INSERT, DELETE",
                   f"organization_id = {_ORG} AND ({_FASILITAS_COCOK} OR facility_id IS NULL)",
                   f"organization_id = {_ORG} AND {_FASILITAS_COCOK}"),
}


def upgrade() -> None:
    op.create_table('organizations',
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('status', sa.Text(), server_default='active', nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('active', 'suspended')", name='ck_organizations_status'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('facilities',
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('timezone', sa.Text(), server_default='Asia/Jakarta', nullable=False),
    sa.Column('status', sa.Text(), server_default='active', nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('active', 'inactive')", name='ck_facilities_status'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('organization_id', 'id', name='uq_facilities_org_id'),
    sa.UniqueConstraint('organization_id', 'name', name='uq_facilities_org_name')
    )
    op.create_table('users',
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('email', sa.Text(), nullable=False),
    sa.Column('full_name', sa.Text(), nullable=False),
    sa.Column('password_hash', sa.Text(), nullable=True),
    sa.Column('status', sa.Text(), server_default='invited', nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('invited', 'active', 'disabled')", name='ck_users_status'),
    sa.CheckConstraint('email = lower(email)', name='ck_users_email_lower'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('email', name='uq_users_email'),
    sa.UniqueConstraint('organization_id', 'id', name='uq_users_org_id')
    )
    op.create_table('units',
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('parent_id', sa.Uuid(), nullable=True),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('type', sa.Text(), server_default='outpatient', nullable=False),
    sa.Column('status', sa.Text(), server_default='active', nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('active', 'inactive')", name='ck_units_status'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'parent_id'], ['units.organization_id', 'units.facility_id', 'units.id'], name='fk_units_parent'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id'], ['facilities.organization_id', 'facilities.id'], name='fk_units_facility'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('facility_id', 'name', name='uq_units_facility_name'),
    sa.UniqueConstraint('organization_id', 'facility_id', 'id', name='uq_units_scope_id')
    )
    op.create_table('user_roles',
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('role', sa.Text(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=True),
    sa.Column('unit_id', sa.Uuid(), nullable=True),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("facility_id IS NOT NULL OR role IN ('organization_admin', 'auditor')", name='ck_user_roles_org_scope'),
    sa.CheckConstraint("role IN ('organization_admin', 'facility_admin', 'manager', 'auditor', 'registration', 'nurse', 'doctor', 'medical_records', 'pharmacist', 'lab_radiology', 'billing', 'other_clinician')", name='ck_user_roles_role'),
    sa.CheckConstraint('unit_id IS NULL OR facility_id IS NOT NULL', name='ck_user_roles_unit_scope'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'unit_id'], ['units.organization_id', 'units.facility_id', 'units.id'], name='fk_user_roles_unit'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id'], ['facilities.organization_id', 'facilities.id'], name='fk_user_roles_facility'),
    sa.ForeignKeyConstraint(['organization_id', 'user_id'], ['users.organization_id', 'users.id'], name='fk_user_roles_user'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'role', 'facility_id', 'unit_id', name='uq_user_roles', postgresql_nulls_not_distinct=True)
    )

    for tabel, (izin, terlihat, ditulis) in KEBIJAKAN.items():
        op.execute(f"ALTER TABLE {tabel} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tabel} FORCE ROW LEVEL SECURITY")  # berlaku juga untuk pemilik tabel
        # USING untuk DELETE memakai syarat tulis, jadi role tingkat organisasi tidak bisa dihapus admin fasilitas.
        op.execute(f"CREATE POLICY baca ON {tabel} FOR SELECT USING ({terlihat})")
        op.execute(f"CREATE POLICY tambah ON {tabel} FOR INSERT WITH CHECK ({ditulis})")
        op.execute(f"CREATE POLICY ubah ON {tabel} FOR UPDATE USING ({ditulis}) WITH CHECK ({ditulis})")
        op.execute(f"CREATE POLICY hapus ON {tabel} FOR DELETE USING ({ditulis})")
        op.execute(f"GRANT {izin} ON {tabel} TO medasst_app")


def downgrade() -> None:
    op.drop_table('user_roles')
    op.drop_table('units')
    op.drop_table('users')
    op.drop_table('facilities')
    op.drop_table('organizations')
