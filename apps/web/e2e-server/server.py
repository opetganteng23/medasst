"""Server sebenarnya dengan database baru yang berisi data simulasi, untuk `npm run e2e:server`.

Butuh PostgreSQL dan TEST_PG_PASSWORD, sama seperti pytest. Database lama dengan nama yang sama dihapus.
"""
import os
import sys
import tempfile
from pathlib import Path

import psycopg
from sqlalchemy import create_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from medasst.crypto import new_key  # noqa: E402
from medasst.db.siapkan import siapkan  # noqa: E402

DB, PASSWORD = "medasst_e2e", "simulasi-e2e-1234"
host, port, sandi = os.getenv("PGHOST", "127.0.0.1"), int(os.getenv("PGPORT", "5432")), os.environ["TEST_PG_PASSWORD"]
with psycopg.connect(host=host, port=port, user="postgres", password=sandi, dbname="postgres", autocommit=True) as c:
    c.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
env = siapkan(host, port, sandi, DB)
# Pengaturan dibaca saat medasst.config dimuat, jadi server dijalankan sebagai proses baru di akhir berkas ini.
os.environ |= env | {"DATA_KEY": new_key(), "SMTP_HOST": "", "DEMO_MODE": "true",
                            "AUDIO_DIR": tempfile.mkdtemp(prefix="medasst-e2e-"), "PUBLIC_URL": "http://127.0.0.1:8010"}

from medasst.db.simulasi import isi  # noqa: E402

isi(create_engine(env["DATABASE_OWNER_URL"]), PASSWORD)
os.chdir(Path(__file__).resolve().parents[3])
perintah = [sys.executable, "-m", "uvicorn", "medasst.main:app", "--port", "8010", "--log-level", "warning"]
os.execv(sys.executable, perintah)
