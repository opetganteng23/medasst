"""Dijalankan Alembic lewat medasst.db.migrate, dengan koneksi yang sudah dibuka."""
from alembic import context

from medasst.db.models import Base

context.configure(connection=context.config.attributes["connection"], target_metadata=Base.metadata)
with context.begin_transaction():
    context.run_migrations()
