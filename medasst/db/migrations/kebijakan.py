"""Potongan kebijakan Row-Level Security yang dipakai beberapa migrasi."""
from alembic import op


def pengaturan(nama: str) -> str:
    return f"NULLIF(current_setting('app.{nama}', true), '')"


ORG = f"organization_id = {pengaturan('organization_id')}::uuid"
# Isi klinis: hanya fasilitas tempat pengguna bertugas. Tanpa penugasan, tidak ada baris yang terlihat.
KLINIS = f"{ORG} AND facility_id = ANY(string_to_array({pengaturan('facility_ids')}, ',')::uuid[])"
PLATFORM = f"{pengaturan('platform')} = 'on'"      # hanya untuk tabel tanpa isi klinis


def pasang(tabel: str, izin: str, terlihat: str = ORG, ditulis: str | None = None) -> None:
    op.execute(f"ALTER TABLE {tabel} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {tabel} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY baca ON {tabel} FOR SELECT USING ({terlihat})")
    op.execute(f"CREATE POLICY tambah ON {tabel} FOR INSERT WITH CHECK ({ditulis or terlihat})")
    op.execute(f"CREATE POLICY ubah ON {tabel} FOR UPDATE USING ({ditulis or terlihat})")
    op.execute(f"CREATE POLICY hapus ON {tabel} FOR DELETE USING ({ditulis or terlihat})")
    op.execute(f"GRANT {izin} ON {tabel} TO medasst_app")
