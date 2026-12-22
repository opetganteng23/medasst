"""Tahap 5 — cek otomatis oleh SISTEM (aturan program biasa, bukan AI).

Hasilnya berupa daftar peringatan untuk dokter; tidak ada yang diubah otomatis.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from . import evidence

ROOT = Path(__file__).resolve().parent.parent

# Daftar kecil ICD-10 yang sering dipakai di layanan primer. Untuk daftar lengkap,
# taruh file icd10.csv (kolom: kode,nama) di folder proyek, mis. dari WHO / Kemenkes.
ICD10_UMUM = {
    "A01.0": "Demam tifoid", "A09": "Diare dan gastroenteritis infeksi", "A15.0": "TB paru",
    "A90": "Demam dengue", "A91": "Demam berdarah dengue", "B01.9": "Varisela",
    "B35.4": "Tinea korporis", "B37.0": "Kandidiasis oral", "B86": "Skabies",
    "D64.9": "Anemia", "E11.9": "Diabetes melitus tipe 2 tanpa komplikasi",
    "E78.5": "Hiperlipidemia", "E79.0": "Hiperurisemia", "F41.9": "Gangguan cemas",
    "G43.9": "Migren", "G44.2": "Tension-type headache", "H10.9": "Konjungtivitis",
    "H66.9": "Otitis media", "I10": "Hipertensi esensial", "I50.9": "Gagal jantung",
    "J00": "Nasofaringitis akut (common cold)", "J01.9": "Sinusitis akut", "J02.9": "Faringitis akut",
    "J03.9": "Tonsilitis akut", "J06.9": "ISPA", "J11.1": "Influenza", "J18.9": "Pneumonia",
    "J20.9": "Bronkitis akut", "J30.4": "Rinitis alergi", "J45.9": "Asma",
    "K04.7": "Abses periapikal", "K21.9": "GERD", "K29.7": "Gastritis", "K30": "Dispepsia",
    "K59.0": "Konstipasi", "L02.9": "Abses kulit", "L20.9": "Dermatitis atopik",
    "L23.9": "Dermatitis kontak alergi", "L50.9": "Urtikaria", "M54.5": "Nyeri punggung bawah",
    "M79.1": "Mialgia", "M10.9": "Gout", "M17.9": "Osteoartritis lutut", "N39.0": "Infeksi saluran kemih",
    "R05": "Batuk", "R10.4": "Nyeri perut", "R11": "Mual dan muntah", "R42": "Pusing / vertigo",
    "R50.9": "Demam", "R51": "Nyeri kepala", "T78.4": "Alergi", "Z00.0": "Pemeriksaan umum",
    "H81.1": "BPPV", "K52.9": "Gastroenteritis non-infeksi", "O80": "Persalinan normal",
}

ICD10_RE = re.compile(r"^[A-Z]\d{2}(\.\d{1,2})?$")

# Kelompok alergi -> obat yang perlu diwaspadai (sederhana; perluas sesuai formularium).
ALERGI_KELAS = {
    "penisilin": ["amoxicillin", "amoksisilin", "ampicillin", "ampisilin", "penicillin", "penisilin", "co-amoxiclav"],
    "sulfa": ["cotrimoxazole", "kotrimoksazol", "sulfamethoxazole", "sulfametoksazol"],
    "nsaid": ["ibuprofen", "asam mefenamat", "mefenamic", "diclofenac", "natrium diklofenak", "ketoprofen",
              "piroxicam", "meloxicam", "aspirin", "asetosal"],
    "sefalosporin": ["cefadroxil", "sefadroksil", "cefixime", "sefiksim", "ceftriaxone", "cephalexin"],
}
# Sebutan lain untuk sebuah kelompok, di luar nama kelompok dan nama obat anggotanya.
ALERGI_ALIAS = {"penicillin": "penisilin", "obat anti nyeri": "nsaid", "antinyeri": "nsaid"}


def _obat_terkait(alergi: str) -> set[str]:
    """Semua obat dari kelompok yang disebut, lewat nama kelompok, nama anggotanya, atau sebutan lain."""
    kelas = {k for k, obat in ALERGI_KELAS.items() if k in alergi or any(o in alergi for o in obat)}
    kelas |= {k for alias, k in ALERGI_ALIAS.items() if alias in alergi}
    return {o for k in kelas for o in ALERGI_KELAS[k]}


FREK_RE = re.compile(r"(\d\s*[x×]\s*(sehari|\d)|[sbtq]\.?\s?d\.?\s?d|tiap\s+\d+\s*jam|per\s+\d+\s*jam|"
                     r"sekali sehari|\d+\s*kali|p\.?r\.?n|bila perlu|bila demam|bila nyeri|malam)", re.I)
KEKUATAN_RE = re.compile(r"\d+([.,]\d+)?\s*(mg|g|mcg|µg|ml|iu|unit|%)", re.I)


def _icd10_list() -> dict[str, str]:
    path = ROOT / "icd10.csv"
    if path.exists():
        with path.open(encoding="utf-8") as f:
            return {r[0].strip().upper(): r[1].strip() for r in csv.reader(f) if len(r) >= 2}
    return ICD10_UMUM


def _alergi_teks(soap: dict, triase: dict | None) -> list[str]:
    items = list((soap.get("subjective") or {}).get("alergi") or [])
    if triase:
        items += triase.get("alergi") or []
    out = []
    for i in items:
        t = f"{i.get('label', '')} {i.get('nilai', '')}".lower()
        if not re.search(r"\btidak ada\b|\bdisangkal\b|\bnegatif\b|^\s*-\s*$", t):
            out.append(t)
    return out


def check(soap: dict, triase: dict | None = None) -> list[dict]:
    """Kembalikan daftar {jenis, pesan, lokasi, tingkat: 'info'|'peringatan'|'bahaya'}. Temuan dengan
    `memblokir` menahan persetujuan. `soap` harus sudah melewati evidence.attach()."""
    hasil: list[dict] = evidence.findings(soap)
    icd = _icd10_list()
    pakai_lengkap = (ROOT / "icd10.csv").exists()

    for i, d in enumerate((soap.get("assessment") or {}).get("diagnosis") or []):
        kode = (d.get("icd10_kode") or "").strip().upper()
        loc = f"assessment.diagnosis[{i}]"
        if not kode:
            hasil.append({"jenis": "icd10", "tingkat": "peringatan", "lokasi": loc,
                          "pesan": f"Diagnosis '{d.get('nama')}' belum punya kode ICD-10."})
        elif not ICD10_RE.match(kode):
            hasil.append({"jenis": "icd10", "tingkat": "bahaya", "lokasi": loc,
                          "pesan": f"Format kode ICD-10 '{kode}' tidak valid."})
        elif kode not in icd and kode.split(".")[0] not in icd:
            hasil.append({"jenis": "icd10", "tingkat": "peringatan" if pakai_lengkap else "info", "lokasi": loc,
                          "pesan": f"Kode {kode} tidak ada di daftar ICD-10 "
                                   + ("" if pakai_lengkap else "lokal (daftar ringkas; tambahkan icd10.csv)") + "."})
        if not d.get("diucapkan_dokter"):
            hasil.append({"jenis": "diagnosis", "tingkat": "peringatan", "lokasi": loc,
                          "pesan": f"Diagnosis '{d.get('nama')}' tidak diucapkan eksplisit oleh dokter."})

    alergi = _alergi_teks(soap, triase)
    for i, r in enumerate((soap.get("plan") or {}).get("resep") or []):
        nama = (r.get("nama_obat") or "").lower()
        loc = f"plan.resep[{i}]"
        if not r.get("kekuatan") or not KEKUATAN_RE.search(r.get("kekuatan") or ""):
            hasil.append({"jenis": "dosis", "tingkat": "peringatan", "lokasi": loc,
                          "pesan": f"{r.get('nama_obat')}: kekuatan obat (mis. 500 mg) belum jelas."})
        if not r.get("frekuensi") or not FREK_RE.search(r.get("frekuensi") or ""):
            hasil.append({"jenis": "dosis", "tingkat": "peringatan", "lokasi": loc,
                          "pesan": f"{r.get('nama_obat')}: aturan pakai/frekuensi belum berformat wajar."})
        for a in alergi:
            terkait = _obat_terkait(a)
            kata_alergi = [w for w in re.findall(r"[a-z]{4,}", a) if w not in {"alergi", "obat", "riwayat"}]
            if any(t in nama for t in terkait) or any(w in nama for w in kata_alergi):
                hasil.append({"jenis": "alergi", "tingkat": "bahaya", "lokasi": loc,
                              "pesan": f"{r.get('nama_obat')} mungkin bertentangan "
                                       f"dengan riwayat alergi: '{a.strip()}'."})
    return hasil
