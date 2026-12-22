"""Aturan keselamatan catatan (MTS 8.2 dan 8.2a). Program biasa, bukan AI, dan selalu dijalankan ulang di server.

Tingkat keparahan dan rentang angka di sini [PROPOSED]: dokter penanggung jawab harus menyetujuinya sebelum pasien
nyata. Tidak adanya temuan bukan berarti resep aman.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from uuid import UUID, uuid5

from . import evidence
from .validators import FREK_RE, ICD10_RE, KEKUATAN_RE, _icd10_list, _obat_terkait

VERSION = "2026-12-22"
_NS = UUID("6f0d6a7e-3b51-4b0a-9f0e-6b1f4c1a2d10")


@dataclass(frozen=True)
class Rule:
    severity: str
    blocking: bool
    bypassable: bool        # dokter boleh lanjut dengan alasan tertulis (D-3)
    name: str


RULES = {
    "SAF-001": Rule("critical", True, False, "Bukti tidak ditemukan"),
    "SAF-002": Rule("high", True, False, "Diagnosis belum dinyatakan dokter"),
    "SAF-003": Rule("high", True, True, "Aturan pakai obat belum lengkap"),
    "SAF-004": Rule("critical", True, True, "Obat bertentangan dengan alergi"),
    "SAF-005": Rule("high", True, False, "Format tanda vital tidak terbaca"),
    "SAF-006": Rule("warning", False, True, "Tanda vital berbeda dari triase"),
    "SAF-007": Rule("warning", False, True, "Status alergi belum diketahui"),
    "SAF-008": Rule("warning", False, True, "Obat ganda"),
    "SAF-009": Rule("high", True, False, "Data pasien tidak konsisten"),
    "SAF-010": Rule("warning", True, True, "Isian wajib kosong"),
    "SAF-013": Rule("high", True, False, "Format kode ICD-10 salah"),
    "SAF-014": Rule("warning", False, True, "Kode ICD-10 tidak ada di daftar"),
    "SAF-015": Rule("high", True, True, "Tanda vital di luar rentang wajar"),
    # Tambahan terhadap MTS: isian yang ditandai AI atau dokter perlu dikonfirmasi tidak boleh ikut disetujui.
    "SAF-016": Rule("high", True, False, "Isian belum dikonfirmasi"),
}


@dataclass
class Context:
    sex: str = ""
    allergy_status: str = "unknown"
    allergies: list[str] = field(default_factory=list)
    vitals: dict[str, float] = field(default_factory=dict)      # dari triase yang sudah dikonfirmasi


# (nama, satuan, pola label, terendah, tertinggi)
VITALS: dict[str, tuple[str, str, str, float, float]] = {
    "systolic": ("Tekanan sistolik", "mmHg", "", 60, 260),
    "diastolic": ("Tekanan diastolik", "mmHg", "", 30, 160),
    "pulse": ("Nadi", "x/menit", r"nadi|denyut|heart rate|\bhr\b", 30, 220),
    "temperature": ("Suhu", "°C", r"suhu|temperatur", 34, 42),
    "respiratory_rate": ("Laju napas", "x/menit", r"napas|nafas|respirat|\brr\b", 6, 60),
    "spo2": ("Saturasi oksigen", "%", r"satur|spo", 70, 100),
    "weight": ("Berat badan", "kg", r"berat|\bbb\b", 1, 300),
    "height": ("Tinggi badan", "cm", r"tinggi|\btb\b", 30, 230),
    "glucose": ("Gula darah", "mg/dL", r"gula|gds|gdp|glukosa", 30, 600),
    "pain": ("Skala nyeri", "/10", r"nyeri|\bnrs\b|\bvas\b", 0, 10),
}
_TD = re.compile(r"tekanan darah|tensi|\btd\b|blood pressure", re.I)
_ANGKA = re.compile(r"\d+(?:[.,]\d+)?")


def _floats(teks: str) -> list[float]:
    return [float(x.replace(",", ".")) for x in _ANGKA.findall(teks or "")]


def read_vital(label: str, nilai: str) -> dict[str, float] | None:
    """Angka dari satu isian tanda vital. None bila jenisnya dikenal tetapi angkanya tidak terbaca, {} bila bukan
    tanda vital yang dikenal."""
    if _TD.search(label or ""):
        m = re.search(r"(\d{2,3})\s*(?:/|per)\s*(\d{2,3})", nilai or "", re.I)
        return {"systolic": float(m[1]), "diastolic": float(m[2])} if m else None
    for k, (_, _, pola, _, _) in VITALS.items():
        if pola and re.search(pola, label or "", re.I):
            angka = _floats(nilai)
            return {k: angka[0]} if angka else None
    return {}


def out_of_range(key: str, v: float) -> bool:
    return not VITALS[key][3] <= v <= VITALS[key][4]


def _finding(note_id: UUID, rule: str, path: str, message: str, dasar: object) -> dict:
    """ID tetap sama selama isinya sama. Begitu isian diubah, alasan lama tidak lagi berlaku."""
    isi = hashlib.sha256(json.dumps(dasar, sort_keys=True, default=str).encode()).hexdigest()
    r = RULES[rule]
    return {"id": uuid5(_NS, f"{note_id}|{rule}|{isi}"), "rule": rule, "rule_version": VERSION, "title": r.name,
            "severity": r.severity, "path": path, "message": message, "blocking": r.blocking,
            "bypassable": r.bypassable, "resolution": None}


def _inti(item: dict) -> dict:
    return {k: v for k, v in item.items() if k not in ("start_ms", "end_ms", "waktu", "bukti_valid", "diubah_dokter")}


def evaluate(note_id: UUID, soap: dict, ctx: Context) -> list[dict]:
    """`soap` harus sudah melewati evidence.attach()."""
    out: list[dict] = []

    def temuan(rule, path, pesan, dasar):
        out.append(_finding(note_id, rule, path, pesan, dasar))

    for path, item in evidence.iter_items(soap):
        nama = item.get("label") or item.get("nama") or item.get("nama_obat") or item.get("pemeriksaan") or "Isian"
        if item.get("source_type") != evidence.MANUAL and not item.get("bukti_valid"):
            temuan("SAF-001", path, f"{nama}: buktinya tidak ditemukan. Perbaiki, hapus, atau tulis ulang sendiri.",
                   _inti(item))
        elif "[perlu konfirmasi" in json.dumps(item, ensure_ascii=False):
            temuan("SAF-016", path, f'{nama}: lengkapi isian ini dan hapus tulisan "[perlu konfirmasi dokter]".',
                   _inti(item))
        elif item.get("perlu_konfirmasi"):
            temuan("SAF-016", path, f"{nama}: periksa isian ini, lalu tandai sudah benar.", _inti(item))

    dx = soap["assessment"]["diagnosis"]
    icd = _icd10_list()
    for i, d in enumerate(dx):
        path, kode = f"assessment.diagnosis[{i}]", (d.get("icd10_kode") or "").strip().upper()
        if d.get("source_type") != evidence.MANUAL and not d.get("diucapkan_dokter"):
            temuan("SAF-002", path, f"{d['nama']}: tidak terdengar diucapkan dokter. Konfirmasi atau hapus.", _inti(d))
        if kode and not ICD10_RE.match(kode):
            temuan("SAF-013", path, f"Kode ICD-10 '{kode}' tidak sesuai format, misalnya J06.9.", kode)
        elif not kode:
            temuan("SAF-014", path, f"{d['nama']}: belum ada kode ICD-10.", d["nama"])
        elif kode not in icd and kode.split(".")[0] not in icd:
            temuan("SAF-014", path, f"Kode {kode} tidak ada di daftar ICD-10 yang terpasang.", kode)
        if kode.startswith("O") and ctx.sex == "male":
            temuan("SAF-009", path, f"{d['nama']} adalah diagnosis kehamilan, tetapi pasien tercatat laki-laki.", kode)

    _obat(soap, ctx, temuan)
    _vital(soap["objective"]["tanda_vital"], ctx, temuan)

    if not soap["subjective"]["keluhan_utama"]:
        temuan("SAF-010", "subjective.keluhan_utama", "Keluhan utama masih kosong.", "keluhan_utama")
    if not dx:
        temuan("SAF-010", "assessment.diagnosis", "Diagnosis masih kosong.", "diagnosis")
    if ctx.allergy_status == "unknown":
        temuan("SAF-007", "subjective.alergi",
               "Alergi pasien belum diketahui. Tanyakan sebelum memberi resep.", "alergi")
    urut = {"critical": 0, "high": 1, "warning": 2, "info": 3}
    unik = {f["id"]: f for f in out}
    return sorted(unik.values(), key=lambda f: (not f["blocking"], urut[f["severity"]], f["rule"], f["path"]))


def _teks_alergi(soap: dict, ctx: Context) -> list[str]:
    draf = [f"{a.get('label', '')} {a.get('nilai', '')}".lower() for a in soap["subjective"]["alergi"]]
    draf = [t for t in draf if not re.search(r"\btidak (?:ada|punya)\b|\bdisangkal\b|\bnegatif\b|^\s*-\s*$", t)]
    semua = dict.fromkeys(a.strip().lower() for a in [*ctx.allergies, *draf])
    # "alergi penisilin (ruam)" dari catatan adalah alergi yang sama dengan "penisilin" di data pasien.
    return [a for a in semua if not any(b != a and b in a for b in semua)]


def _bertentangan(obat: str, alergi: str) -> bool:
    kata = {w for w in re.findall(r"[a-z]{4,}", alergi) if w not in ("alergi", "obat", "riwayat", "ruam", "gatal")}
    return any(t in obat for t in _obat_terkait(alergi)) or any(w in obat for w in kata)


def _obat(soap: dict, ctx: Context, temuan) -> None:
    alergi, terlihat = _teks_alergi(soap, ctx), {}
    for i, r in enumerate(soap["plan"]["resep"]):
        path, nama = f"plan.resep[{i}]", r["nama_obat"].strip()
        kurang = [label for label, ok in (
            ("kekuatan", KEKUATAN_RE.search(r.get("kekuatan") or "")), ("dosis", (r.get("dosis") or "").strip()),
            ("frekuensi", FREK_RE.search(r.get("frekuensi") or ""))) if not ok]
        if kurang:
            temuan("SAF-003", path, f"{nama}: {', '.join(kurang)} belum jelas.", _inti(r))
        kecil = nama.lower()
        cocok = [a for a in alergi if _bertentangan(kecil, a)]
        if cocok:       # satu temuan per obat, supaya dokter menulis alasannya sekali
            temuan("SAF-004", path, f"{nama} mungkin bertentangan dengan alergi yang tercatat: {', '.join(cocok)}.",
                   [kecil, sorted(cocok)])
        kunci = re.sub(r"\W+", " ", re.sub(KEKUATAN_RE, "", kecil)).strip()
        if kunci in terlihat:
            temuan("SAF-008", path, f"{nama} tertulis lebih dari sekali di resep.", [kunci, i])
        terlihat[kunci] = i


def _vital(items: list[dict], ctx: Context, temuan) -> None:
    for i, v in enumerate(items):
        path, angka = f"objective.tanda_vital[{i}]", read_vital(v["label"], v["nilai"])
        if angka is None:
            temuan("SAF-005", path, f"{v['label']}: angka '{v['nilai']}' tidak terbaca.", [v["label"], v["nilai"]])
            continue
        for k, n in angka.items():
            nama, satuan, _, _, _ = VITALS[k]
            if out_of_range(k, n):
                temuan("SAF-015", path, f"{nama} {n:g} {satuan} di luar rentang wajar. Periksa lagi.", [k, n])
            if k in ctx.vitals and ctx.vitals[k] != n:
                temuan("SAF-006", path, f"{nama} di catatan {n:g}, sedangkan di triase {ctx.vitals[k]:g} {satuan}.",
                       [k, n, ctx.vitals[k]])
        if angka.get("diastolic", 0) >= angka.get("systolic", 999):
            temuan("SAF-015", path, "Tekanan diastolik tidak lebih rendah dari sistolik.", [v["nilai"]])
