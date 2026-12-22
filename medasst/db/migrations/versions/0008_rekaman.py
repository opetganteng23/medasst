"""rekaman"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from medasst.db.migrations.kebijakan import KLINIS, ORG, PLATFORM, pasang

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('entitlement_notices',
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('entitlement_id', sa.Uuid(), nullable=False),
    sa.Column('ends_on', sa.Date(), nullable=False),
    sa.Column('days', sa.Integer(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['entitlement_id'], ['entitlements.id'], ),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('entitlement_id', 'ends_on', 'days', name='uq_entitlement_notices')
    )
    op.create_table('recordings',
    sa.Column('encounter_id', sa.Uuid(), nullable=False),
    sa.Column('purpose', sa.Text(), nullable=False),
    sa.Column('status', sa.Text(), server_default='CREATED', nullable=False),
    sa.Column('mime', sa.Text(), nullable=False),
    sa.Column('size', sa.Integer(), nullable=True),
    sa.Column('chunks', sa.Integer(), nullable=True),
    sa.Column('checksum', sa.Text(), nullable=True),
    sa.Column('created_by', sa.Uuid(), nullable=False),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("purpose IN ('triage', 'consultation')", name='ck_recordings_purpose'),
    sa.CheckConstraint("status IN ('CREATED', 'UPLOADING', 'UPLOADED', 'VERIFIED', 'DELETED')", name='ck_recordings_status'),
    sa.ForeignKeyConstraint(['organization_id', 'created_by'], ['users.organization_id', 'users.id'], name='fk_recordings_created_by'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'encounter_id'], ['encounters.organization_id', 'encounters.facility_id', 'encounters.id'], name='fk_recordings_encounter'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('organization_id', 'facility_id', 'id', name='uq_recordings_scope_id')
    )
    op.create_index('ix_recordings_encounter', 'recordings', ['encounter_id'], unique=False)
    op.create_table('ai_jobs',
    sa.Column('unit_id', sa.Uuid(), nullable=False),
    sa.Column('encounter_id', sa.Uuid(), nullable=False),
    sa.Column('recording_id', sa.Uuid(), nullable=False),
    sa.Column('status', sa.Text(), server_default='QUEUED', nullable=False),
    sa.Column('attempts', sa.Integer(), server_default='0', nullable=False),
    sa.Column('next_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('lease', sa.Uuid(), nullable=True),
    sa.Column('error_code', sa.Text(), nullable=True),
    sa.Column('retryable', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('correlation_id', sa.Uuid(), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('QUEUED', 'TRANSCRIBING', 'AWAITING_SPEAKERS', 'DEIDENTIFYING', 'EXTRACTING', 'DRAFTING', 'VALIDATING', 'READY_FOR_REVIEW', 'FAILED', 'CANCELLED', 'EXPIRED')", name='ck_ai_jobs_status'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'encounter_id'], ['encounters.organization_id', 'encounters.facility_id', 'encounters.id'], name='fk_ai_jobs_encounter'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'recording_id'], ['recordings.organization_id', 'recordings.facility_id', 'recordings.id'], name='fk_ai_jobs_recording'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'unit_id'], ['units.organization_id', 'units.facility_id', 'units.id'], name='fk_ai_jobs_unit'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('organization_id', 'facility_id', 'id', name='uq_ai_jobs_scope_id'),
    sa.UniqueConstraint('recording_id', name='uq_ai_jobs_recording')
    )
    op.create_index('ix_ai_jobs_due', 'ai_jobs', ['next_at'], unique=False, postgresql_where=sa.text('next_at IS NOT NULL'))
    op.create_index('ix_ai_jobs_encounter', 'ai_jobs', ['encounter_id'], unique=False)
    op.create_table('transcripts',
    sa.Column('recording_id', sa.Uuid(), nullable=False),
    sa.Column('segments', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('suggested_roles', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'"), nullable=False),
    sa.Column('confirmed_roles', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('confirmed_by', sa.Uuid(), nullable=True),
    sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('triage_draft', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('purged_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'confirmed_by'], ['users.organization_id', 'users.id'], name='fk_transcripts_confirmed_by'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'recording_id'], ['recordings.organization_id', 'recordings.facility_id', 'recordings.id'], name='fk_transcripts_recording'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('recording_id', name='uq_transcripts_recording')
    )
    op.create_table('ai_calls',
    sa.Column('unit_id', sa.Uuid(), nullable=False),
    sa.Column('job_id', sa.Uuid(), nullable=False),
    sa.Column('task', sa.Text(), nullable=False),
    sa.Column('provider', sa.Text(), nullable=False),
    sa.Column('model', sa.Text(), nullable=False),
    sa.Column('prompt_version', sa.Text(), nullable=True),
    sa.Column('status', sa.Text(), nullable=False),
    sa.Column('duration_ms', sa.Integer(), nullable=False),
    sa.Column('audio_seconds', sa.Double(), nullable=True),
    sa.Column('input_tokens', sa.Integer(), nullable=True),
    sa.Column('output_tokens', sa.Integer(), nullable=True),
    sa.Column('cost_usd', sa.Double(), nullable=True),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'job_id'], ['ai_jobs.organization_id', 'ai_jobs.facility_id', 'ai_jobs.id'], name='fk_ai_calls_job'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'unit_id'], ['units.organization_id', 'units.facility_id', 'units.id'], name='fk_ai_calls_unit'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_ai_calls_time', 'ai_calls', ['facility_id', 'created_at'], unique=False)
    pasang("recordings", "SELECT, INSERT, UPDATE", KLINIS)
    pasang("transcripts", "SELECT, INSERT, UPDATE", KLINIS)
    # Keduanya tanpa isi klinis. Worker dan admin aplikasi membacanya lintas organisasi.
    pasang("ai_jobs", "SELECT, INSERT, UPDATE", f"({KLINIS}) OR {PLATFORM}")
    pasang("ai_calls", "SELECT, INSERT", f"({ORG}) OR {PLATFORM}", KLINIS)
    pasang("entitlement_notices", "SELECT, INSERT", PLATFORM)


def downgrade() -> None:
    op.drop_index('ix_ai_calls_time', table_name='ai_calls')
    op.drop_table('ai_calls')
    op.drop_table('transcripts')
    op.drop_index('ix_ai_jobs_encounter', table_name='ai_jobs')
    op.drop_index('ix_ai_jobs_due', table_name='ai_jobs', postgresql_where=sa.text('next_at IS NOT NULL'))
    op.drop_table('ai_jobs')
    op.drop_index('ix_recordings_encounter', table_name='recordings')
    op.drop_table('recordings')
    op.drop_table('entitlement_notices')
