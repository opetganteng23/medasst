"""Skema JSON keluaran Claude (dipaksa lewat structured outputs).

Setiap isian membawa `bukti` (kutipan kata per kata), sumbernya (`source_type`, `source_id`), dan
`perlu_konfirmasi` (true bila tidak jelas / tidak lengkap / tidak diucapkan eksplisit).
Waktu dan hasil verifikasi kutipan tidak diminta dari AI; keduanya ditambahkan server (lihat evidence.py).
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class Sumber(BaseModel):
    source_type: Literal["TRANSCRIPT_SEGMENT", "TRIAGE"]
    source_id: str          # "seg-3", atau nama isian triase, mis. "nadi"
    bukti: str              # kutipan persis dari segmen itu ("" bila dari data triase)
    perlu_konfirmasi: bool


class Isian(Sumber):
    label: str              # mis. "Tekanan darah", "Nyeri kepala"
    nilai: str              # isi; tulis "[perlu konfirmasi dokter]" bila tidak jelas


# ---------- Triase perawat ----------
class TriaseResult(BaseModel):
    tekanan_darah: Isian | None
    nadi: Isian | None
    suhu: Isian | None
    laju_napas: Isian | None
    saturasi_o2: Isian | None
    berat_badan: Isian | None
    tinggi_badan: Isian | None
    gula_darah: Isian | None
    skala_nyeri: Isian | None
    keluhan_utama: Isian | None
    keluhan_lain: list[Isian]
    alergi: list[Isian]
    catatan_perawat: list[Isian]
    bagian_tidak_jelas: list[str]


# ---------- Peran pembicara ----------
class PeranPembicara(BaseModel):
    speaker: str
    peran: Literal["dokter", "pasien", "pendamping", "perawat", "lainnya", "SPEAKER_UNKNOWN"]
    alasan: str


class UsulanPeran(BaseModel):
    peran: list[PeranPembicara]


# ---------- SOAP ----------
class Diagnosis(Sumber):
    nama: str
    jenis: Literal["kerja", "banding"]
    diucapkan_dokter: bool          # true hanya jika dokter menyebutnya
    icd10_kode: str                 # SARAN kode, wajib diverifikasi dokter
    icd10_nama: str


class Resep(Sumber):
    nama_obat: str
    kekuatan: str | None         # mis. "500 mg"; null bila tidak diucapkan
    dosis: str | None            # mis. "1 tablet"
    frekuensi: str | None        # mis. "3x sehari"
    rute: str | None
    durasi: str | None
    jumlah: str | None
    instruksi: str | None        # mis. "sesudah makan", "bila demam"


class OrderPemeriksaan(Sumber):
    pemeriksaan: str
    alasan: str | None


class Subjective(BaseModel):
    keluhan_utama: Isian | None
    riwayat_penyakit_sekarang: list[Isian]
    riwayat_penyakit_dahulu: list[Isian]
    riwayat_obat: list[Isian]
    alergi: list[Isian]
    riwayat_keluarga_sosial: list[Isian]


class Objective(BaseModel):
    tanda_vital: list[Isian]
    pemeriksaan_fisik: list[Isian]


class Assessment(BaseModel):
    diagnosis: list[Diagnosis]


class Plan(BaseModel):
    resep: list[Resep]
    order_lab_penunjang: list[OrderPemeriksaan]
    tindakan: list[Isian]
    edukasi: list[Isian]
    tindak_lanjut: list[Isian]
    rujukan: Isian | None        # null bila rujukan tidak dibahas


class SOAPNote(BaseModel):
    subjective: Subjective
    objective: Objective
    assessment: Assessment
    plan: Plan
    bagian_tidak_jelas: list[str]
    ringkasan_singkat: str
