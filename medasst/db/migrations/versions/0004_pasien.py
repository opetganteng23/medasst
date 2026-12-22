"""pasien"""
import sqlalchemy as sa
from alembic import op

from medasst.db.migrations.kebijakan import KLINIS, pasang

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('counters',
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('value', sa.Integer(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id'], ['facilities.organization_id', 'facilities.id'], name='fk_counters_facility'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('facility_id', 'name', name='uq_counters_name')
    )
    op.create_table('patients',
    sa.Column('mrn', sa.Text(), nullable=False),
    sa.Column('full_name', sa.Text(), nullable=False),
    sa.Column('name_key', sa.Text(collation='C'), nullable=False),
    sa.Column('birth_date', sa.Date(), nullable=False),
    sa.Column('sex', sa.Text(), nullable=False),
    sa.Column('nik', sa.Text(), nullable=True),
    sa.Column('nik_index', sa.Text(), nullable=True),
    sa.Column('phone', sa.Text(), nullable=True),
    sa.Column('address', sa.Text(), nullable=True),
    sa.Column('allergy_status', sa.Text(), server_default='unknown', nullable=False),
    sa.Column('merged_into_id', sa.Uuid(), nullable=True),
    sa.Column('merge_reason', sa.Text(), nullable=True),
    sa.Column('merged_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_by', sa.Uuid(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("allergy_status IN ('unknown', 'none', 'present')", name='ck_patients_allergy_status'),
    sa.CheckConstraint("sex IN ('female', 'male')", name='ck_patients_sex'),
    sa.ForeignKeyConstraint(['organization_id', 'created_by'], ['users.organization_id', 'users.id'], name='fk_patients_created_by'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'merged_into_id'], ['patients.organization_id', 'patients.facility_id', 'patients.id'], name='fk_patients_merged_into'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id'], ['facilities.organization_id', 'facilities.id'], name='fk_patients_facility'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('facility_id', 'mrn', name='uq_patients_mrn'),
    sa.UniqueConstraint('organization_id', 'facility_id', 'id', name='uq_patients_scope_id')
    )
    op.create_index('ix_patients_birth', 'patients', ['facility_id', 'birth_date'], unique=False)
    op.create_index('ix_patients_name', 'patients', ['facility_id', 'name_key'], unique=False)
    op.create_index('uq_patients_nik', 'patients', ['facility_id', 'nik_index'], unique=True, postgresql_where=sa.text('merged_into_id IS NULL'))
    op.create_table('allergies',
    sa.Column('patient_id', sa.Uuid(), nullable=False),
    sa.Column('substance', sa.Text(), nullable=False),
    sa.Column('reaction', sa.Text(), nullable=False),
    sa.Column('recorded_by', sa.Uuid(), nullable=False),
    sa.Column('voided_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('voided_reason', sa.Text(), nullable=True),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'patient_id'], ['patients.organization_id', 'patients.facility_id', 'patients.id'], name='fk_allergies_patient'),
    sa.ForeignKeyConstraint(['organization_id', 'recorded_by'], ['users.organization_id', 'users.id'], name='fk_allergies_recorded_by'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_allergies_patient', 'allergies', ['patient_id'], unique=False)
    for tabel in ("counters", "patients", "allergies"):
        pasang(tabel, "SELECT, INSERT, UPDATE", KLINIS)


def downgrade() -> None:
    op.drop_index('ix_allergies_patient', table_name='allergies')
    op.drop_table('allergies')
    op.drop_index('uq_patients_nik', table_name='patients', postgresql_where=sa.text('merged_into_id IS NULL'))
    op.drop_index('ix_patients_name', table_name='patients')
    op.drop_index('ix_patients_birth', table_name='patients')
    op.drop_table('patients')
    op.drop_table('counters')
