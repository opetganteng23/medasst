"""Verifikasi bukti: memastikan setiap isian buatan AI benar-benar punya sumber (MTS 6.5, SAF-001).

`attach()` menambahkan ke setiap isian:
- bukti_valid : True/False; None untuk isian manual, yang tidak membutuhkan kutipan
- start_ms, end_ms, waktu : diambil dari segmen, bukan dari AI
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator

from .stt import mmss

MANUAL = "MANUAL"


def iter_items(node, path: str = "") -> Iterator[tuple[str, dict]]:
    """Semua isian yang membawa bukti, beserta lokasinya, mis. 'plan.resep[0]'."""
    if isinstance(node, dict):
        if "bukti" in node:
            yield path, node
        else:
            for k, v in node.items():
                yield from iter_items(v, f"{path}.{k}" if path else k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from iter_items(v, f"{path}[{i}]")


def _norm(text: str) -> str:
    """Abaikan huruf besar, tanda baca, dan spasi ganda. Batas kata tetap dijaga."""
    text = unicodedata.normalize("NFKC", text).lower()
    return " " + " ".join(re.findall(r"\w+", text)) + " "


def _numbers(text: str) -> set[str]:
    return {n.replace(",", ".") for n in re.findall(r"\d+(?:[.,]\d+)?", text or "")}


def _find_segment(item: dict, segments: list[dict]) -> dict | None:
    quote = _norm(item.get("bukti") or "")
    if not quote.strip():
        return None
    # Segmen yang disebut AI didahulukan; bila ID-nya keliru, kutipannya tetap bisa ditemukan di segmen lain.
    ordered = sorted(segments, key=lambda s: s["id"] != item.get("source_id"))
    return next((s for s in ordered if quote in _norm(s["text"])), None)


def _triage_supports(item: dict, triase: dict | None) -> bool:
    source = (triase or {}).get(item.get("source_id") or "")
    values = [v.get("nilai") or "" for v in (source if isinstance(source, list) else [source]) if isinstance(v, dict)]
    if not any(v.strip() for v in values):
        return False
    return _numbers(item.get("nilai", "")) <= set().union(*(_numbers(v) for v in values))


def attach(note: dict, segments: list[dict], triase: dict | None = None) -> dict:
    for _, item in iter_items(note):
        seg = None
        if item.get("source_type") == MANUAL:
            item.update(source_id="", bukti="", bukti_valid=None)
        elif item.get("source_type") == "TRIAGE":
            item["bukti_valid"] = _triage_supports(item, triase)
        else:
            seg = _find_segment(item, segments)
            item["bukti_valid"] = seg is not None
            if seg:
                item["source_id"] = seg["id"]
        item["start_ms"] = seg["start_ms"] if seg else None
        item["end_ms"] = seg["end_ms"] if seg else None
        item["waktu"] = mmss(item["start_ms"])
    return note


def findings(note: dict) -> list[dict]:
    """SAF-001 untuk setiap isian buatan AI yang buktinya tidak ditemukan. Memblokir persetujuan."""
    out = []
    for path, item in iter_items(note):
        if item.get("source_type") != MANUAL and not item.get("bukti_valid"):
            nama = item.get("label") or item.get("nama") or item.get("nama_obat") or item.get("pemeriksaan") or "Isian"
            sumber = "data triase" if item.get("source_type") == "TRIAGE" else "transkrip"
            out.append({"kode": "SAF-001", "jenis": "bukti", "tingkat": "bahaya", "memblokir": True, "lokasi": path,
                        "pesan": f"{nama}: buktinya tidak ditemukan di {sumber}. Hapus isian ini, "
                                 "atau tandai sebagai isian manual bila Anda yakin isinya benar."})
    return out
