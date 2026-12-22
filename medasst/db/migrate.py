"""Migrasi skema: `python -m medasst.db.migrate [revisi]`. Tanpa revisi, naik ke versi terbaru."""
from __future__ import annotations

import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, create_engine

from ..config import settings


def alembic_config(connection: Connection) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations").replace("%", "%%"))
    cfg.attributes["connection"] = connection
    return cfg


def migrate(url: str, revision: str = "head", *, down: bool = False) -> None:
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            (command.downgrade if down else command.upgrade)(alembic_config(conn), revision)
    finally:
        engine.dispose()


if __name__ == "__main__":
    if not settings.database_owner_url:
        sys.exit("DATABASE_OWNER_URL belum diisi. Jalankan siapkan-database.bat.")
    migrate(settings.database_owner_url, *sys.argv[1:2])
    print("Struktur database sudah versi terbaru.")
