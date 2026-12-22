"""Matriks izin (MTS 3.2a, [PROPOSED]). Satu-satunya tempat yang menentukan role mana boleh melakukan apa.

Admin sengaja tidak punya izin apa pun ke isi klinis. Admin aplikasi (developer) bukan role: lihat
`Principal.platform_admin`.
"""
from __future__ import annotations

_ORG, _FAC, _MGR, _AUD = "organization_admin", "facility_admin", "manager", "auditor"
_REG, _NURSE, _DOC, _MR = "registration", "nurse", "doctor", "medical_records"
_PHARM, _LAB, _BILL, _OTHER = "pharmacist", "lab_radiology", "billing", "other_clinician"
_CARE = {_REG, _NURSE, _DOC, _MR}

PERMISSIONS: dict[str, set[str]] = {
    # Pengelolaan
    "user.read": {_ORG, _FAC, _AUD},
    "user.manage": {_ORG, _FAC},
    "facility.read": {_ORG, _FAC, _MGR, _AUD},
    "facility.manage": {_ORG, _FAC},
    "audit.read": {_ORG, _FAC, _AUD},
    "usage.read": {_ORG, _FAC, _MGR, _AUD},
    "report.create": {_ORG, _FAC, _MGR, _AUD},
    "security.read": {_ORG, _FAC, _AUD},
    "security.manage": {_ORG, _FAC},
    "feature.manage": {_ORG, _FAC},
    # Pasien dan kunjungan
    "patient.read": _CARE | {_PHARM, _LAB, _BILL, _OTHER},
    "patient.contact": _CARE,                    # NIK tersamar, telepon, dan alamat
    "patient.write": {_REG, _MR},
    "patient.merge": {_MR},
    "patient.history": {_NURSE, _DOC, _MR},
    "allergy.read": {_NURSE, _DOC, _MR, _PHARM, _LAB, _OTHER},
    "allergy.write": {_NURSE, _DOC},
    "encounter.read": _CARE | {_PHARM, _LAB, _BILL, _OTHER},
    "encounter.create": {_REG},
    "encounter.transition": {_REG, _NURSE, _DOC},
    "consent.write": {_REG, _NURSE, _DOC},
    "triage.read": {_NURSE, _DOC, _MR, _OTHER},
    "triage.write": {_NURSE},
    # Rekaman, AI, dan catatan
    "recording.create": {_NURSE, _DOC},
    "transcript.read": {_NURSE, _DOC},
    "note.read": {_NURSE, _DOC, _MR},            # perawat hanya setelah disetujui
    "note.write": {_DOC},
    "note.approve": {_DOC},
    "document.read": {_DOC, _MR},
    "document.create": {_DOC},
    "record.export": {_MR},
}

# Role yang bisa mengubah hak orang lain atau melihat log wajib memakai MFA.
PRIVILEGED = {_ORG, _FAC, _AUD}
ORG_ROLES = {_ORG, _AUD}


def allows(memberships: list[dict], permission: str, facility_id=None, unit_id=None) -> bool:
    """`facility_id`/`unit_id` diisi bila datanya sudah diketahui. Tanpa itu, cukup punya izinnya di mana pun."""
    roles = PERMISSIONS[permission]
    return any(
        m["role"] in roles
        and (facility_id is None or m["facility"] is None or m["facility"]["id"] == facility_id)
        and (unit_id is None or m["unit"] is None or m["unit"]["id"] == unit_id)
        for m in memberships)
