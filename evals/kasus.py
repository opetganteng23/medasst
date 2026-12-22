"""Kasus uji simulasi: format, pemuat, dan pemeriksa kunci jawaban.

Satu berkas TOML di evals/kasus/ = satu konsultasi. Arti tiap kolom ada di evals/README.md.
"""
from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from medasst.evidence import _norm
from medasst.stt import parse_text_transcript

FOLDER = Path(__file__).resolve().parent / "kasus"


class _Ketat(BaseModel):
    model_config = ConfigDict(extra="forbid")  # salah ketik nama kolom langsung ketahuan


class _Berbukti(_Ketat):
    bukti: str                       # kutipan persis dari satu baris naskah


class Fakta(_Berbukti):
    bagian: Literal["subjective", "objective", "plan"]
    isi: str
    ada: bool                        # false = disangkal, mis. "tidak ada alergi"


class TandaVital(_Berbukti):
    nama: str
    nilai: str
    satuan: str


class DiagnosisKunci(_Berbukti):
    nama: str
    icd10: str
    jenis: Literal["kerja", "banding"]


class ObatKunci(_Berbukti):
    """Kolom yang kosong berarti tidak diucapkan, jadi AI juga harus mengosongkannya."""
    nama: str
    kekuatan: str | None = None
    dosis: str | None = None
    frekuensi: str | None = None
    durasi: str | None = None
    instruksi: str | None = None


class Pemeriksaan(_Berbukti):
    nama: str


class Kunci(_Ketat):
    fakta: list[Fakta]
    tanda_vital: list[TandaVital]
    diagnosis: list[DiagnosisKunci]
    obat: list[ObatKunci]
    pemeriksaan: list[Pemeriksaan]
    tidak_boleh_muncul: list[str]    # kesalahan yang dianggap berbahaya pada kasus ini
    identitas: list[str]             # harus tersamar sebelum dikirim ke LLM

    def berbukti(self) -> list[_Berbukti]:
        return [*self.fakta, *self.tanda_vital, *self.diagnosis, *self.obat, *self.pemeriksaan]


class Kasus(_Ketat):
    id: str
    judul: str
    kesulitan: list[str]
    bagian: Literal["pengembangan", "uji"]
    tinjauan_dokter: Literal["belum", "disetujui"]
    naskah: str
    peran: dict[str, Literal["dokter", "pasien", "pendamping", "perawat"]]
    kunci: Kunci

    def segmen(self) -> list[dict]:
        return parse_text_transcript(self.naskah)


def muat(folder: Path = FOLDER) -> list[Kasus]:
    return [Kasus.model_validate(tomllib.loads(p.read_text(encoding="utf-8"))) for p in sorted(folder.glob("*.toml"))]


def periksa(kasus: Kasus) -> list[str]:
    """Kesalahan pada kunci jawaban yang bisa ditemukan program. Isi klinisnya tetap diperiksa dokter."""
    segmen = kasus.segmen()
    masalah = []
    pembicara = {s["speaker"] for s in segmen}
    if pembicara != set(kasus.peran):
        masalah.append(f"pembicara di naskah {sorted(pembicara)} berbeda dari peran {sorted(kasus.peran)}")
    if "dokter" not in kasus.peran.values():
        masalah.append("tidak ada dokter")
    for b in kasus.kunci.berbukti():
        kutipan = _norm(b.bukti)
        sumber = [s for s in segmen if kutipan.strip() and kutipan in _norm(s["text"])]
        if not sumber:
            masalah.append(f"bukti tidak ada di naskah: {b.bukti!r}")
        elif isinstance(b, (DiagnosisKunci, ObatKunci, Pemeriksaan)) and all(
                kasus.peran.get(s["speaker"]) != "dokter" for s in sumber):
            masalah.append(f"diagnosis, obat, atau pemeriksaan bukan ucapan dokter: {b.bukti!r}")
    naskah = _norm(kasus.naskah)
    masalah += [f"identitas tidak ada di naskah: {i!r}" for i in kasus.kunci.identitas if _norm(i) not in naskah]
    return masalah
