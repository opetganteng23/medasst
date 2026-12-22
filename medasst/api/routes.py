"""Endpoint /api/v1 selain login. Aturan bersama ada di core.py."""
from fastapi import APIRouter

from . import audit_logs, encounters, entitlements, facilities, patients, users
from .core import GUARDS
from .errors import PREFIX

router = APIRouter(prefix=PREFIX, dependencies=GUARDS)
for modul in (users, facilities, audit_logs, patients, entitlements, encounters):
    router.include_router(modul.router)
