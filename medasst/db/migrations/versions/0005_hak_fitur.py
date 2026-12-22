"""hak_fitur"""
import sqlalchemy as sa
from alembic import op

from medasst.db.migrations.kebijakan import ORG, PLATFORM, pasang

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('entitlements',
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=True),
    sa.Column('unit_id', sa.Uuid(), nullable=True),
    sa.Column('feature', sa.Text(), nullable=False),
    sa.Column('source', sa.Text(), nullable=False),
    sa.Column('quota', sa.Integer(), nullable=True),
    sa.Column('starts_on', sa.Date(), nullable=False),
    sa.Column('ends_on', sa.Date(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('contract_no', sa.Text(), nullable=True),
    sa.Column('created_by', sa.Uuid(), nullable=False),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("feature NOT LIKE 'core.%%'", name='ck_entitlements_not_core'),
    sa.CheckConstraint("source IN ('PLAN', 'ADDON', 'TRIAL', 'PILOT')", name='ck_entitlements_source'),
    sa.CheckConstraint('ends_on >= starts_on', name='ck_entitlements_period'),
    sa.CheckConstraint('quota > 0', name='ck_entitlements_quota'),
    sa.CheckConstraint('unit_id IS NULL OR facility_id IS NOT NULL', name='ck_entitlements_unit_scope'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'unit_id'], ['units.organization_id', 'units.facility_id', 'units.id'], name='fk_entitlements_unit'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id'], ['facilities.organization_id', 'facilities.id'], name='fk_entitlements_facility'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name='fk_entitlements_organization'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_entitlements_org', 'entitlements', ['organization_id', 'feature'], unique=False)
    op.create_table('unit_features',
    sa.Column('unit_id', sa.Uuid(), nullable=False),
    sa.Column('feature', sa.Text(), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("feature NOT LIKE 'core.%%'", name='ck_unit_features_not_core'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'unit_id'], ['units.organization_id', 'units.facility_id', 'units.id'], name='fk_unit_features_unit'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('unit_id', 'feature', name='uq_unit_features')
    )
    op.create_table('usage_events',
    sa.Column('unit_id', sa.Uuid(), nullable=False),
    sa.Column('feature', sa.Text(), nullable=False),
    sa.Column('stage', sa.Text(), nullable=False),
    sa.Column('event_key', sa.Text(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=True),
    sa.Column('role', sa.Text(), nullable=False),
    sa.Column('result', sa.Text(), nullable=False),
    sa.Column('error_code', sa.Text(), nullable=True),
    sa.Column('duration_ms', sa.Integer(), nullable=True),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'unit_id'], ['units.organization_id', 'units.facility_id', 'units.id'], name='fk_usage_events_unit'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('event_key', name='uq_usage_events_key')
    )
    op.create_index('ix_usage_events_time', 'usage_events', ['facility_id', 'created_at'], unique=False)
    pasang("entitlements", "SELECT, INSERT, UPDATE", f"({ORG}) OR {PLATFORM}", PLATFORM)
    pasang("unit_features", "SELECT, INSERT, UPDATE", ORG)
    op.execute(f"CREATE POLICY platform ON unit_features FOR SELECT USING ({PLATFORM})")
    pasang("usage_events", "SELECT, INSERT", f"({ORG}) OR {PLATFORM}", ORG)


def downgrade() -> None:
    op.drop_index('ix_usage_events_time', table_name='usage_events')
    op.drop_table('usage_events')
    op.drop_table('unit_features')
    op.drop_index('ix_entitlements_org', table_name='entitlements')
    op.drop_table('entitlements')
