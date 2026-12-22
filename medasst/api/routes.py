"""Endpoint /api/v1 selain login. Aturan bersama ada di core.py."""
from fastapi import APIRouter

from . import audit_logs, documents, encounters, entitlements, facilities, insights, notes, patients, recordings, users
from .core import GUARDS
from .errors import PREFIX

router = APIRouter(prefix=PREFIX, dependencies=GUARDS)
for modul in (users, facilities, audit_logs, patients, entitlements, encounters, notes, documents, recordings,
              insights):
    router.include_router(modul.router)
