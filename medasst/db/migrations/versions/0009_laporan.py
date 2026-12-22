"""laporan"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from medasst.db.migrations.kebijakan import ORG, PLATFORM, pasang

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('security_alerts',
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=True),
    sa.Column('rule', sa.Text(), nullable=False),
    sa.Column('key', sa.Text(), nullable=False),
    sa.Column('severity', sa.Text(), nullable=False),
    sa.Column('actor_id', sa.Uuid(), nullable=True),
    sa.Column('count', sa.Integer(), nullable=False),
    sa.Column('status', sa.Text(), server_default='new', nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('handled_by', sa.Uuid(), nullable=True),
    sa.Column('handled_by_name', sa.Text(), nullable=True),
    sa.Column('handled_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("severity IN ('SEV-1', 'SEV-2', 'SEV-3', 'SEV-4')", name='ck_security_alerts_severity'),
    sa.CheckConstraint("status IN ('new', 'checking', 'resolved', 'not_an_issue')", name='ck_security_alerts_status'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('key', name='uq_security_alerts_key')
    )
    op.create_index('ix_security_alerts_org', 'security_alerts', ['organization_id', 'created_at'], unique=False)
    op.create_table('reports',
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('created_by', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('format', sa.Text(), nullable=False),
    sa.Column('filters', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('filename', sa.Text(), nullable=False),
    sa.Column('content', sa.LargeBinary(), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("format IN ('xlsx', 'pptx')", name='ck_reports_format'),
    sa.CheckConstraint("kind IN ('usage', 'security')", name='ck_reports_kind'),
    sa.ForeignKeyConstraint(['organization_id', 'created_by'], ['users.organization_id', 'users.id'], name='fk_reports_created_by'),
    sa.PrimaryKeyConstraint('id')
    )
    op.add_column('ai_jobs', sa.Column('failed_stage', sa.Text(), nullable=True))
    op.add_column('usage_events', sa.Column('value', sa.Double(), nullable=True))
    # Laporan dan peringatan: organisasi sendiri, atau admin aplikasi dan worker.
    pasang("reports", "SELECT, INSERT, DELETE", f"({ORG}) OR {PLATFORM}")
    pasang("security_alerts", "SELECT, INSERT, UPDATE", f"({ORG}) OR {PLATFORM}")


def downgrade() -> None:
    op.drop_column('usage_events', 'value')
    op.drop_column('ai_jobs', 'failed_stage')
    op.drop_table('reports')
    op.drop_index('ix_security_alerts_org', table_name='security_alerts')
    op.drop_table('security_alerts')
