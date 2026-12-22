"""kunjungan"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from medasst.db.migrations.kebijakan import KLINIS, pasang

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('encounters',
    sa.Column('patient_id', sa.Uuid(), nullable=False),
    sa.Column('unit_id', sa.Uuid(), nullable=False),
    sa.Column('doctor_id', sa.Uuid(), nullable=False),
    sa.Column('payer', sa.Text(), nullable=False),
    sa.Column('visit_date', sa.Date(), nullable=False),
    sa.Column('queue_no', sa.Integer(), nullable=False),
    sa.Column('status', sa.Text(), server_default='TERDAFTAR', nullable=False),
    sa.Column('held_from', sa.Text(), nullable=True),
    sa.Column('triage_skipped_reason', sa.Text(), nullable=True),
    sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_by', sa.Uuid(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("(status = 'DITUNDA') = (held_from IS NOT NULL)", name='ck_encounters_held'),
    sa.CheckConstraint("status IN ('TERDAFTAR', 'MENUNGGU_TRIASE', 'TRIASE', 'MENUNGGU_DOKTER', 'KONSULTASI', 'MENUNGGU_REVIEW', 'SELESAI', 'BATAL', 'DITUNDA')", name='ck_encounters_status'),
    sa.ForeignKeyConstraint(['organization_id', 'created_by'], ['users.organization_id', 'users.id'], name='fk_encounters_created_by'),
    sa.ForeignKeyConstraint(['organization_id', 'doctor_id'], ['users.organization_id', 'users.id'], name='fk_encounters_doctor'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'patient_id'], ['patients.organization_id', 'patients.facility_id', 'patients.id'], name='fk_encounters_patient'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'unit_id'], ['units.organization_id', 'units.facility_id', 'units.id'], name='fk_encounters_unit'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('organization_id', 'facility_id', 'id', name='uq_encounters_scope_id'),
    sa.UniqueConstraint('unit_id', 'visit_date', 'queue_no', name='uq_encounters_queue')
    )
    op.create_index('ix_encounters_patient', 'encounters', ['patient_id'], unique=False)
    op.create_table('consents',
    sa.Column('encounter_id', sa.Uuid(), nullable=False),
    sa.Column('status', sa.Text(), nullable=False),
    sa.Column('given_by', sa.Text(), nullable=False),
    sa.Column('relationship', sa.Text(), nullable=False),
    sa.Column('text_version', sa.Text(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('recorded_by', sa.Uuid(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('granted', 'refused', 'withdrawn')", name='ck_consents_status'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'encounter_id'], ['encounters.organization_id', 'encounters.facility_id', 'encounters.id'], name='fk_consents_encounter'),
    sa.ForeignKeyConstraint(['organization_id', 'recorded_by'], ['users.organization_id', 'users.id'], name='fk_consents_recorded_by'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_consents_encounter', 'consents', ['encounter_id', 'created_at'], unique=False)
    op.create_table('encounter_events',
    sa.Column('encounter_id', sa.Uuid(), nullable=False),
    sa.Column('from_status', sa.Text(), nullable=False),
    sa.Column('to_status', sa.Text(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('actor_id', sa.Uuid(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'actor_id'], ['users.organization_id', 'users.id'], name='fk_encounter_events_actor'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'encounter_id'], ['encounters.organization_id', 'encounters.facility_id', 'encounters.id'], name='fk_encounter_events_encounter'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_encounter_events_encounter', 'encounter_events', ['encounter_id'], unique=False)
    op.create_table('triages',
    sa.Column('encounter_id', sa.Uuid(), nullable=False),
    sa.Column('data', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('updated_by', sa.Uuid(), nullable=False),
    sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('confirmed_by', sa.Uuid(), nullable=True),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('(confirmed_at IS NULL) = (confirmed_by IS NULL)', name='ck_triages_confirmed'),
    sa.ForeignKeyConstraint(['organization_id', 'confirmed_by'], ['users.organization_id', 'users.id'], name='fk_triages_confirmed_by'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'encounter_id'], ['encounters.organization_id', 'encounters.facility_id', 'encounters.id'], name='fk_triages_encounter'),
    sa.ForeignKeyConstraint(['organization_id', 'updated_by'], ['users.organization_id', 'users.id'], name='fk_triages_updated_by'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('encounter_id', name='uq_triages_encounter')
    )
    for tabel in ("encounters", "triages"):
        pasang(tabel, "SELECT, INSERT, UPDATE", KLINIS)
    for tabel in ("encounter_events", "consents"):       # hanya bertambah
        pasang(tabel, "SELECT, INSERT", KLINIS)


def downgrade() -> None:
    op.drop_table('triages')
    op.drop_index('ix_encounter_events_encounter', table_name='encounter_events')
    op.drop_table('encounter_events')
    op.drop_index('ix_consents_encounter', table_name='consents')
    op.drop_table('consents')
    op.drop_index('ix_encounters_patient', table_name='encounters')
    op.drop_table('encounters')
