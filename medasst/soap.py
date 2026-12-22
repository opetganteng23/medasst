"""Isi catatan SOAP: bentuk yang diterima dari browser, isian dari triase, dan asal-usul setiap isian."""
from __future__ import annotations

import copy
import hashlib
import json
import re

from pydantic import ValidationError

from . import evidence
from .safety import VITALS, out_of_range, read_vital
from .schemas import SOAPNote

MAX_CHARS = 200_000
_HITUNGAN = ("bukti_valid", "start_ms", "end_ms", "waktu", "diubah_dokter", "perlu_konfirmasi")
KOSONG: dict = {
    "subjective": {"keluhan_utama": None, "riwayat_penyakit_sekarang": [], "riwayat_penyakit_dahulu": [],
                   "riwayat_obat": [], "alergi": [], "riwayat_keluarga_sosial": []},
    "objective": {"tanda_vital": [], "pemeriksaan_fisik": []},
    "assessment": {"diagnosis": []},
    "plan": {"resep": [], "order_lab_penunjang": [], "tindakan": [], "edukasi": [], "tindak_lanjut": [],
             "rujukan": None},
    "bagian_tidak_jelas": [], "ringkasan_singkat": ""}

# Nama isian triase yang dipakai prompt dan pemeriksa bukti.
_TRIASE = {"pulse": "nadi", "temperature": "suhu", "respiratory_rate": "laju_napas", "spo2": "saturasi_o2",
           "weight": "berat_badan", "height": "tinggi_badan", "glucose": "gula_darah", "pain": "skala_nyeri"}


def from_triage(data: dict) -> dict:
    """Triase terkonfirmasi dalam bentuk yang dibaca AI dan `evidence`."""
    def isian(label, nilai):
        return {"label": label, "nilai": nilai, "perlu_konfirmasi": False}
    v = {k: x["value"] for k, x in data["vitals"].items()}
    out: dict = {}
    if "systolic" in v and "diastolic" in v:
        out["tekanan_darah"] = isian("Tekanan darah", f"{v['systolic']:g}/{v['diastolic']:g} mmHg")
    for k, nama in _TRIASE.items():
        if k in v:
            label, satuan = VITALS[k][:2]
            out[nama] = isian(label, f"{v[k]:g}{'' if satuan in ('%', '/10') else ' '}{satuan}")
    if data["chief_complaint"]:
        out["keluhan_utama"] = isian("Keluhan utama", data["chief_complaint"]["value"])
    if data["allergy_status"] == "none":
        out["alergi"] = [isian("Alergi", "Tidak ada alergi yang diketahui")]
    elif data["allergies"]:
        out["alergi"] = [isian("Alergi", a["substance"] + (f" ({a['reaction']})" if a["reaction"] else ""))
                         for a in data["allergies"]]
    if data["notes"]:
        out["catatan_perawat"] = [isian("Catatan perawat", data["notes"])]
    return out


def from_scratch(triase: dict | None) -> dict:
    """Catatan manual. Isian dari triase sudah terisi, jadi dokter tidak menyalin ulang."""
    s = copy.deepcopy(KOSONG)
    for nama, x in (triase or {}).items():
        def isian(x, nama=nama):
            return {**x, "source_type": "TRIAGE", "source_id": nama, "bukti": ""}
        if nama == "keluhan_utama":
            s["subjective"]["keluhan_utama"] = isian(x)
        elif nama == "alergi":
            s["subjective"]["alergi"] = [isian(a) for a in x]
        elif nama != "catatan_perawat":
            s["objective"]["tanda_vital"].append(isian(x))
    return s


def parse(raw: dict) -> dict:
    """Periksa bentuk kiriman browser dan buang isian yang tidak dikenal. ValueError bila tidak cocok."""
    if len(json.dumps(raw)) > MAX_CHARS:
        raise ValueError("terlalu panjang")
    salinan = copy.deepcopy(raw)
    manual = set()
    for path, item in evidence.iter_items(salinan):
        if item.get("source_type") == evidence.MANUAL:      # skema AI tidak mengenal MANUAL
            manual.add(path)
            item["source_type"], item["source_id"], item["bukti"] = "TRIAGE", "", ""
    try:
        bersih = SOAPNote.model_validate(salinan).model_dump()
    except ValidationError as e:
        raise ValueError(", ".join(".".join(map(str, x["loc"])) for x in e.errors())) from None
    for path, item in evidence.iter_items(bersih):
        if path in manual:
            item["source_type"] = evidence.MANUAL
    return bersih


def _inti(item: dict) -> str:
    return json.dumps({k: v for k, v in item.items() if k not in _HITUNGAN}, sort_keys=True, ensure_ascii=False)


def _bagian(path: str) -> str:
    return path.split("[")[0]


def mark_changes(baru: dict, *asal: dict | None) -> dict:
    """Isian yang mengaku dari AI atau triase harus sama persis dengan aslinya. Bila berbeda sedikit pun, dokter
    sudah mengubahnya, jadi sumbernya menjadi MANUAL."""
    asli = {(_bagian(path), _inti(item)) for sumber in asal if sumber for path, item in evidence.iter_items(sumber)}
    for path, item in evidence.iter_items(baru):
        if item["source_type"] != evidence.MANUAL and (_bagian(path), _inti(item)) not in asli:
            item.update(source_type=evidence.MANUAL, source_id="", bukti="", diubah_dokter=True)
    return baru


def digest(soap: dict) -> str:
    return hashlib.sha256(json.dumps(soap, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def changed_ratio(ai: dict | None, final: dict) -> float | None:
    """Bagian isian AI yang diubah atau dihapus dokter, 0 sampai 1."""
    if not ai:
        return None
    asli = [(_bagian(p), _inti(i)) for p, i in evidence.iter_items(ai)]
    akhir = {(_bagian(p), _inti(i)) for p, i in evidence.iter_items(final)}
    return sum(a not in akhir for a in asli) / len(asli) if asli else None


def uses_ai(soap: dict) -> bool:
    return any(i["source_type"] == "TRANSCRIPT_SEGMENT" for _, i in evidence.iter_items(soap))


_TIDAK_ADA = re.compile(r"\b(?:tidak ada|tidak punya|disangkal|negatif|tanpa alergi)\b", re.I)


def triage_from_ai(hasil: dict) -> dict:
    """Usulan isian triase dari suara, dalam bentuk formulir triase. Perawat memeriksa dan menyimpannya sendiri."""
    vitals, catatan = {}, []
    for nama in ("tekanan_darah", *_TRIASE.values()):
        x = hasil.get(nama)
        if not x:
            continue
        angka = read_vital(x["label"], x["nilai"]) or read_vital(nama.replace("_", " "), x["nilai"])
        if not angka:
            catatan.append(f"{x['label']}: {x['nilai']} (angkanya tidak terbaca)")
        for k, v in (angka or {}).items():
            vitals[k] = {"value": v, "source": "AI", "quote": x["bukti"] or None,
                         "needs_confirmation": x["perlu_konfirmasi"] or not x["bukti_valid"] or out_of_range(k, v)}
    keluhan, alergi = hasil.get("keluhan_utama"), hasil.get("alergi") or []
    ada = [a for a in alergi if not _TIDAK_ADA.search(f"{a['label']} {a['nilai']}")]
    catatan += [f"{x['label']}: {x['nilai']}" for x in [*hasil["keluhan_lain"], *hasil["catatan_perawat"]]]
    return {"vitals": vitals,
            "chief_complaint": keluhan and {
                "value": keluhan["nilai"], "source": "AI", "quote": keluhan["bukti"] or None,
                "needs_confirmation": keluhan["perlu_konfirmasi"] or not keluhan["bukti_valid"]},
            "allergy_status": "present" if ada else "none" if alergi else "unknown",
            "allergies": [{"substance": a["nilai"], "reaction": ""} for a in ada], "notes": "\n".join(catatan)}
