"""Skema JSON keluaran Claude (dipaksa lewat structured outputs).

Setiap isian membawa `bukti` (kutipan kata per kata dari transkrip), `waktu` (mm:ss) dan
`perlu_konfirmasi` (true bila tidak jelas / tidak lengkap / tidak diucapkan eksplisit).
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel


class Isian(BaseModel):
    label: str              # mis. "Tekanan darah", "Nyeri kepala"
    nilai: str              # isi; tulis "[perlu konfirmasi dokter]" bila tidak jelas
    bukti: str              # kutipan persis dari transkrip ("" bila dari data triase)
    waktu: str              # tanda waktu kutipan, format "mm:ss" ("" bila tidak ada)
    perlu_konfirmasi: bool


# ---------- Triase perawat ----------
class TriaseResult(BaseModel):
    tekanan_darah: Optional[Isian]
    nadi: Optional[Isian]
    suhu: Optional[Isian]
    laju_napas: Optional[Isian]
    saturasi_o2: Optional[Isian]
    berat_badan: Optional[Isian]
    tinggi_badan: Optional[Isian]
    gula_darah: Optional[Isian]
    skala_nyeri: Optional[Isian]
    keluhan_utama: Optional[Isian]
    keluhan_lain: list[Isian]
    alergi: list[Isian]
    catatan_perawat: list[Isian]
    bagian_tidak_jelas: list[str]


# ---------- Peran pembicara ----------
class PeranPembicara(BaseModel):
    speaker: str
    peran: Literal["dokter", "pasien", "pendamping", "perawat", "lainnya"]
    alasan: str


class TebakPeran(BaseModel):
    peran: list[PeranPembicara]


# ---------- SOAP ----------
class Diagnosis(BaseModel):
    nama: str
    jenis: Literal["kerja", "banding"]
    diucapkan_dokter: bool          # true hanya jika dokter menyebutnya
    icd10_kode: str                 # SARAN kode, wajib diverifikasi dokter
    icd10_nama: str
    bukti: str
    waktu: str
    perlu_konfirmasi: bool


class Resep(BaseModel):
    nama_obat: str
    kekuatan: Optional[str]         # mis. "500 mg"; null bila tidak diucapkan
    dosis: Optional[str]            # mis. "1 tablet"
    frekuensi: Optional[str]        # mis. "3x sehari"
    rute: Optional[str]
    durasi: Optional[str]
    jumlah: Optional[str]
    instruksi: Optional[str]        # mis. "sesudah makan", "bila demam"
    bukti: str
    waktu: str
    perlu_konfirmasi: bool


class OrderPemeriksaan(BaseModel):
    pemeriksaan: str
    alasan: Optional[str]
    bukti: str
    waktu: str
    perlu_konfirmasi: bool


class Subjective(BaseModel):
    keluhan_utama: Optional[Isian]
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
    rujukan: Optional[Isian]        # null bila rujukan tidak dibahas


class SOAPNote(BaseModel):
    subjective: Subjective
    objective: Objective
    assessment: Assessment
    plan: Plan
    bagian_tidak_jelas: list[str]
    ringkasan_singkat: str
