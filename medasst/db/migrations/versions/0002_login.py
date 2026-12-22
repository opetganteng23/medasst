"""Login: sesi, tautan password, dan catatan login gagal."""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

_ORG = "NULLIF(current_setting('app.organization_id', true), '')::uuid"


def _cocok(kolom: str, nama: str) -> str:
    return f"{kolom} = NULLIF(current_setting('app.{nama}', true), '')"


def _umum() -> list[sa.Column]:
    return [sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False)]


def _pemilik(tabel: str) -> list:
    return [sa.Column("organization_id", sa.Uuid(), nullable=False), sa.Column("user_id", sa.Uuid(), nullable=False),
            sa.ForeignKeyConstraint(["organization_id", "user_id"], ["users.organization_id", "users.id"],
                                    name=f"fk_{tabel}_user")]


def upgrade() -> None:
    waktu = sa.DateTime(timezone=True)
    op.create_table(
        "sessions", *_umum(), *_pemilik("sessions"),
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("last_seen_at", waktu, server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", waktu, nullable=False), sa.Column("revoked_at", waktu),
        sa.Column("ip", sa.Text(), nullable=False), sa.Column("user_agent", sa.Text(), nullable=False),
        sa.UniqueConstraint("token_hash", name="uq_sessions_token_hash"))
    op.create_index("ix_sessions_user", "sessions", ["user_id"])
    op.create_table(
        "password_tokens", *_umum(), *_pemilik("password_tokens"),
        sa.Column("purpose", sa.Text(), nullable=False), sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("expires_at", waktu, nullable=False), sa.Column("used_at", waktu),
        sa.UniqueConstraint("token_hash", name="uq_password_tokens_token_hash"),
        sa.CheckConstraint("purpose IN ('invite', 'reset')", name="ck_password_tokens_purpose"))
    op.create_index("ix_password_tokens_user", "password_tokens", ["user_id"])
    op.create_table("login_failures", *_umum(), sa.Column("email_hash", sa.Text(), nullable=False),
                    sa.Column("ip", sa.Text(), nullable=False))
    op.create_index("ix_login_failures_email", "login_failures", ["email_hash", "created_at"])
    op.create_index("ix_login_failures_ip", "login_failures", ["ip", "created_at"])

    for tabel in ("sessions", "password_tokens", "login_failures"):
        op.execute(f"ALTER TABLE {tabel} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tabel} FORCE ROW LEVEL SECURITY")
    for tabel, kunci in (("sessions", "session_token_hash"), ("password_tokens", "link_token_hash")):
        op.execute(f"CREATE POLICY organisasi ON {tabel} USING (organization_id = {_ORG}) "
                   f"WITH CHECK (organization_id = {_ORG})")
        op.execute(f"CREATE POLICY pemegang_token ON {tabel} FOR SELECT USING ({_cocok('token_hash', kunci)})")
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {tabel} TO medasst_app")
    # Saat login organisasi belum diketahui. Hanya pengguna dengan email yang persis sama yang terlihat.
    op.execute(f"CREATE POLICY login ON users FOR SELECT USING ({_cocok('email', 'login_email')})")
    op.execute(f"CREATE POLICY percobaan ON login_failures FOR SELECT USING "
               f"({_cocok('email_hash', 'login_email_hash')} OR {_cocok('ip', 'login_ip')})")
    op.execute(f"CREATE POLICY catat ON login_failures FOR INSERT WITH CHECK "
               f"({_cocok('email_hash', 'login_email_hash')} AND {_cocok('ip', 'login_ip')})")
    op.execute("GRANT SELECT, INSERT ON login_failures TO medasst_app")


def downgrade() -> None:
    op.execute("DROP POLICY login ON users")
    for tabel in ("login_failures", "password_tokens", "sessions"):
        op.drop_table(tabel)
