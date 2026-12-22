"""catatan"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from medasst.db.migrations.kebijakan import KLINIS, pasang

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('notes',
    sa.Column('encounter_id', sa.Uuid(), nullable=False),
    sa.Column('status', sa.Text(), server_default='DRAFT', nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.Column('origin', sa.Text(), nullable=False),
    sa.Column('soap', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('ai_soap', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('previous_id', sa.Uuid(), nullable=True),
    sa.Column('amend_reason', sa.Text(), nullable=True),
    sa.Column('void_reason', sa.Text(), nullable=True),
    sa.Column('approved_by', sa.Uuid(), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('content_hash', sa.Text(), nullable=True),
    sa.Column('findings', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('copied_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_by', sa.Uuid(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("origin IN ('AI', 'MANUAL')", name='ck_notes_origin'),
    sa.CheckConstraint("status IN ('DRAFT', 'IN_REVIEW', 'APPROVED', 'AMENDED', 'VOIDED')", name='ck_notes_status'),
    sa.ForeignKeyConstraint(['organization_id', 'approved_by'], ['users.organization_id', 'users.id'], name='fk_notes_approved_by'),
    sa.ForeignKeyConstraint(['organization_id', 'created_by'], ['users.organization_id', 'users.id'], name='fk_notes_created_by'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'encounter_id'], ['encounters.organization_id', 'encounters.facility_id', 'encounters.id'], name='fk_notes_encounter'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'previous_id'], ['notes.organization_id', 'notes.facility_id', 'notes.id'], name='fk_notes_previous'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('organization_id', 'facility_id', 'id', name='uq_notes_scope_id')
    )
    op.create_index('uq_notes_approved', 'notes', ['encounter_id'], unique=True, postgresql_where=sa.text("status = 'APPROVED'"))
    op.create_index('uq_notes_draft', 'notes', ['encounter_id'], unique=True, postgresql_where=sa.text("status IN ('DRAFT', 'IN_REVIEW')"))
    op.create_table('documents',
    sa.Column('note_id', sa.Uuid(), nullable=False),
    sa.Column('encounter_id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('title', sa.Text(), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('created_by', sa.Uuid(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('sick_leave', 'referral', 'prescription', 'soap')", name='ck_documents_kind'),
    sa.ForeignKeyConstraint(['organization_id', 'created_by'], ['users.organization_id', 'users.id'], name='fk_documents_created_by'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'encounter_id'], ['encounters.organization_id', 'encounters.facility_id', 'encounters.id'], name='fk_documents_encounter'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'note_id'], ['notes.organization_id', 'notes.facility_id', 'notes.id'], name='fk_documents_note'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_documents_encounter', 'documents', ['encounter_id'], unique=False)
    op.create_table('finding_resolutions',
    sa.Column('note_id', sa.Uuid(), nullable=False),
    sa.Column('finding_id', sa.Uuid(), nullable=False),
    sa.Column('rule', sa.Text(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('resolved_by', sa.Uuid(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'note_id'], ['notes.organization_id', 'notes.facility_id', 'notes.id'], name='fk_finding_resolutions_note'),
    sa.ForeignKeyConstraint(['organization_id', 'resolved_by'], ['users.organization_id', 'users.id'], name='fk_finding_resolutions_resolved_by'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('note_id', 'finding_id', name='uq_finding_resolutions')
    )
    op.create_table('note_revisions',
    sa.Column('note_id', sa.Uuid(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('soap', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('author_id', sa.Uuid(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('facility_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'author_id'], ['users.organization_id', 'users.id'], name='fk_note_revisions_author'),
    sa.ForeignKeyConstraint(['organization_id', 'facility_id', 'note_id'], ['notes.organization_id', 'notes.facility_id', 'notes.id'], name='fk_note_revisions_note'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('note_id', 'version', name='uq_note_revisions_version')
    )
    pasang("notes", "SELECT, INSERT, UPDATE", KLINIS)
    for tabel in ("note_revisions", "finding_resolutions", "documents"):       # hanya bertambah
        pasang(tabel, "SELECT, INSERT", KLINIS)
    op.execute("""
        CREATE FUNCTION kunci_catatan() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.status IN ('APPROVED', 'AMENDED', 'VOIDED') AND (
                (NEW.soap, NEW.version, NEW.encounter_id, NEW.origin, NEW.previous_id, NEW.approved_by, NEW.approved_at,
                 NEW.content_hash, NEW.findings, NEW.amend_reason, NEW.created_at, NEW.created_by)
                IS DISTINCT FROM
                (OLD.soap, OLD.version, OLD.encounter_id, OLD.origin, OLD.previous_id, OLD.approved_by, OLD.approved_at,
                 OLD.content_hash, OLD.findings, OLD.amend_reason, OLD.created_at, OLD.created_by)
                OR NOT (NEW.status = OLD.status OR (OLD.status = 'APPROVED' AND NEW.status IN ('AMENDED', 'VOIDED'))))
            THEN
                RAISE EXCEPTION 'Catatan yang sudah final tidak bisa diubah';
            END IF;
            RETURN NEW;
        END $$""")
    op.execute("CREATE TRIGGER kunci_catatan BEFORE UPDATE ON notes FOR EACH ROW EXECUTE FUNCTION kunci_catatan()")


def downgrade() -> None:
    op.drop_table('note_revisions')
    op.drop_table('finding_resolutions')
    op.drop_index('ix_documents_encounter', table_name='documents')
    op.drop_table('documents')
    op.drop_index('uq_notes_draft', table_name='notes', postgresql_where=sa.text("status IN ('DRAFT', 'IN_REVIEW')"))
    op.drop_index('uq_notes_approved', table_name='notes', postgresql_where=sa.text("status = 'APPROVED'"))
    op.drop_table('notes')
    op.execute("DROP FUNCTION kunci_catatan()")
