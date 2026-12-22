"""Ekspor catatan SOAP yang sudah disetujui dokter ke Markdown."""
from __future__ import annotations

from datetime import datetime


def _flag(x: dict) -> str:
    return " ⚠️ *(perlu konfirmasi)*" if x.get("perlu_konfirmasi") else ""


def _isian(items) -> list[str]:
    if not items:
        return ["- (tidak ada)"]
    if isinstance(items, dict):
        items = [items]
    return [f"- **{i.get('label', '')}**: {i.get('nilai', '')}{_flag(i)}" for i in items if i]


def to_markdown(soap: dict, identity: dict, dokter: str, demo: bool = False) -> str:
    s, o = soap.get("subjective", {}), soap.get("objective", {})
    a, p = soap.get("assessment", {}), soap.get("plan", {})
    now = datetime.now().strftime("%d-%m-%Y %H:%M")
    L = ["# Catatan Medis (SOAP)", "",
         *(["> **DATA CONTOH (mode demo). Bukan catatan pasien.**", ""] if demo else []),
         f"- Pasien: {identity.get('nama', '-')}  |  No. RM: {identity.get('no_rm', '-')}  |  "
         f"Tgl lahir: {identity.get('tgl_lahir', '-')}",
         f"- Tanggal: {now}", f"- Dokter penanggung jawab: {dokter}", ""]
    if soap.get("ringkasan_singkat"):
        L += [f"> {soap['ringkasan_singkat']}", ""]

    L += ["## S — Subjective", "### Keluhan utama", *_isian(s.get("keluhan_utama"))]
    for key, title in [("riwayat_penyakit_sekarang", "Riwayat penyakit sekarang"),
                       ("riwayat_penyakit_dahulu", "Riwayat penyakit dahulu"),
                       ("riwayat_obat", "Riwayat obat"), ("alergi", "Alergi"),
                       ("riwayat_keluarga_sosial", "Riwayat keluarga / sosial")]:
        L += [f"### {title}", *_isian(s.get(key))]

    L += ["", "## O — Objective", "### Tanda vital", *_isian(o.get("tanda_vital")),
          "### Pemeriksaan fisik", *_isian(o.get("pemeriksaan_fisik"))]

    L += ["", "## A — Assessment"]
    dx = a.get("diagnosis") or []
    L += [f"- {d.get('nama')} ({d.get('jenis')}) — ICD-10: **{d.get('icd10_kode')}** {d.get('icd10_nama')}{_flag(d)}"
          for d in dx] or ["- (tidak ada)"]

    L += ["", "## P — Plan", "### Resep"]
    rx = p.get("resep") or []
    for r in rx:
        detail = ", ".join(v for v in [r.get("kekuatan"), r.get("dosis"), r.get("frekuensi"), r.get("rute"),
                                       r.get("durasi"), r.get("jumlah") and f"jumlah {r['jumlah']}",
                                       r.get("instruksi")] if v)
        L.append(f"- R/ {r.get('nama_obat')} — {detail or '(detail belum diisi)'}{_flag(r)}")
    if not rx:
        L.append("- (tidak ada)")
    L += ["### Order lab / penunjang"]
    L += [f"- {x.get('pemeriksaan')}{' — ' + x['alasan'] if x.get('alasan') else ''}{_flag(x)}"
          for x in p.get("order_lab_penunjang") or []] or ["- (tidak ada)"]
    for key, title in [("tindakan", "Tindakan"), ("edukasi", "Edukasi"), ("tindak_lanjut", "Tindak lanjut")]:
        L += [f"### {title}", *_isian(p.get(key))]

    L += ["", "---", f"Disetujui oleh {dokter} pada {now}. Draf disusun dengan bantuan AI dan telah ditinjau dokter.",
          "Kode ICD-10 adalah saran dan telah diverifikasi dokter."]
    return "\n".join(L) + "\n"
