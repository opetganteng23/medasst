"""mfa_audit_dan_pengaturan"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from medasst.db.migrations.kebijakan import ORG, PLATFORM, pasang

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('audit_logs',
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=True),
    sa.Column('unit_id', sa.Uuid(), nullable=True),
    sa.Column('actor_id', sa.Uuid(), nullable=True),
    sa.Column('actor_name', sa.Text(), nullable=False),
    sa.Column('actor_role', sa.Text(), nullable=False),
    sa.Column('action', sa.Text(), nullable=False),
    sa.Column('target_type', sa.Text(), nullable=False),
    sa.Column('target_id', sa.Uuid(), nullable=True),
    sa.Column('result', sa.Text(), nullable=False),
    sa.Column('detail', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('ip', sa.Text(), nullable=False),
    sa.Column('user_agent', sa.Text(), nullable=False),
    sa.Column('correlation_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("result IN ('ok', 'denied', 'failed')", name='ck_audit_logs_result'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_audit_logs_org_time', 'audit_logs', ['organization_id', 'created_at', 'id'], unique=False)
    op.create_index('ix_audit_logs_target', 'audit_logs', ['organization_id', 'target_id'], unique=False)
    op.create_table('consent_texts',
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('created_by', sa.Uuid(), nullable=True),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'created_by'], ['users.organization_id', 'users.id'], name='fk_consent_texts_created_by'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id'], ['facilities.organization_id', 'facilities.id'], name='fk_consent_texts_facility'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('facility_id', 'version', name='uq_consent_texts_version')
    )
    op.create_table('idempotency_keys',
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('key', sa.Text(), nullable=False),
    sa.Column('fingerprint', sa.Text(), nullable=False),
    sa.Column('response', sa.Text(), nullable=True),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'user_id'], ['users.organization_id', 'users.id'], name='fk_idempotency_keys_user'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'key', name='uq_idempotency_keys')
    )
    op.create_table('note_templates',
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id'], ['facilities.organization_id', 'facilities.id'], name='fk_note_templates_facility'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('facility_id', 'name', name='uq_note_templates_name')
    )
    op.create_table('vocab_terms',
    sa.Column('term', sa.Text(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id'], ['facilities.organization_id', 'facilities.id'], name='fk_vocab_terms_facility'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('facility_id', 'term', name='uq_vocab_terms_term')
    )
    op.create_table('doctor_schedules',
    sa.Column('unit_id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('weekday', sa.Integer(), nullable=False),
    sa.Column('starts', sa.Time(), nullable=False),
    sa.Column('ends', sa.Time(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('ends > starts', name='ck_doctor_schedules_time'),
    sa.CheckConstraint('weekday BETWEEN 1 AND 7', name='ck_doctor_schedules_weekday'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'unit_id'], ['units.organization_id', 'units.facility_id', 'units.id'], name='fk_doctor_schedules_unit'),
    sa.ForeignKeyConstraint(['organization_id', 'user_id'], ['users.organization_id', 'users.id'], name='fk_doctor_schedules_user'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('unit_id', 'user_id', 'weekday', 'starts', name='uq_doctor_schedules')
    )
    op.add_column('facilities', sa.Column('address', sa.Text(), server_default='', nullable=False))
    op.add_column('facilities', sa.Column('phone', sa.Text(), server_default='', nullable=False))
    op.add_column('facilities', sa.Column('audio_days', sa.Integer(), server_default='7', nullable=False))
    op.add_column('facilities', sa.Column('transcript_days', sa.Integer(), server_default='90', nullable=False))
    op.add_column('sessions', sa.Column('mfa_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column('platform_admin', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('users', sa.Column('last_login_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column('mfa_secret', sa.Text(), nullable=True))
    op.add_column('users', sa.Column('mfa_enabled_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column('mfa_last_step', sa.BigInteger(), nullable=True))
    op.add_column('users', sa.Column('mfa_recovery', postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False))
    # Log hanya bisa ditambah: tidak ada izin UPDATE atau DELETE untuk aplikasi.
    pasang("audit_logs", "SELECT, INSERT", f"({ORG}) OR {PLATFORM}")
    pasang("idempotency_keys", "SELECT, INSERT, UPDATE, DELETE")
    pasang("consent_texts", "SELECT, INSERT")
    for tabel in ("doctor_schedules", "note_templates", "vocab_terms"):
        pasang(tabel, "SELECT, INSERT, UPDATE, DELETE")
    # Admin aplikasi melihat daftar RS dan poli, tanpa isi klinis.
    for tabel in ("organizations", "facilities", "units"):
        op.execute(f"CREATE POLICY platform ON {tabel} FOR SELECT USING ({PLATFORM})")
    # Aplikasi tidak boleh bisa menjadikan siapa pun admin aplikasi.
    op.execute("REVOKE INSERT, UPDATE ON users FROM medasst_app")
    kolom = ("email, full_name, password_hash, status, last_login_at, mfa_secret, mfa_enabled_at, mfa_last_step, "
             "mfa_recovery")
    op.execute(f"GRANT INSERT (id, organization_id, {kolom}), UPDATE ({kolom}) ON users TO medasst_app")


def downgrade() -> None:
    op.execute("GRANT INSERT, UPDATE ON users TO medasst_app")
    for tabel in ("organizations", "facilities", "units"):
        op.execute(f"DROP POLICY platform ON {tabel}")
    op.drop_column('users', 'mfa_recovery')
    op.drop_column('users', 'mfa_last_step')
    op.drop_column('users', 'mfa_enabled_at')
    op.drop_column('users', 'mfa_secret')
    op.drop_column('users', 'last_login_at')
    op.drop_column('users', 'platform_admin')
    op.drop_column('sessions', 'mfa_at')
    op.drop_column('facilities', 'transcript_days')
    op.drop_column('facilities', 'audio_days')
    op.drop_column('facilities', 'phone')
    op.drop_column('facilities', 'address')
    op.drop_table('doctor_schedules')
    op.drop_table('vocab_terms')
    op.drop_table('note_templates')
    op.drop_table('idempotency_keys')
    op.drop_table('consent_texts')
    op.drop_index('ix_audit_logs_target', table_name='audit_logs')
    op.drop_index('ix_audit_logs_org_time', table_name='audit_logs')
    op.drop_table('audit_logs')
