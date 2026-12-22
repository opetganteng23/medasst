"""Setiap perintah dijalankan sebagai proses sendiri, jadi impornya harus berhasil tanpa modul lain dimuat dulu."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MODUL = sorted(".".join(p.relative_to(ROOT).with_suffix("").parts) for p in (ROOT / "medasst").rglob("*.py")
               if "migrations" not in p.parts and p.name != "__init__.py")


@pytest.mark.parametrize("modul", MODUL)
def test_impor_di_proses_baru(modul):
    r = subprocess.run([sys.executable, "-c", f"import {modul}"], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
