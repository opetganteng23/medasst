"""Ekspor catatan SOAP yang sudah disetujui dokter ke Markdown dan teks biasa."""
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


def rx_line(r: dict) -> str:
    detail = ", ".join(v for v in (r.get("dosis"), r.get("frekuensi"), r.get("rute"), r.get("durasi"),
                                   r.get("jumlah") and f"jumlah {r['jumlah']}", r.get("instruksi")) if v)
    return " ".join(filter(None, (r["nama_obat"], r.get("kekuatan")))) + (f": {detail}" if detail else "")


def sections(soap: dict) -> list[tuple[str, list[str]]]:
    """Isi catatan sebagai (judul, baris). Bagian kosong dilewati."""
    s, o, p = soap["subjective"], soap["objective"], soap["plan"]

    def isian(x):
        return [f"{i['label']}: {i['nilai']}" for i in ([x] if isinstance(x, dict) else x or [])]

    def tanpa_ulang(judul, baris):      # "Alergi: Udang" di bawah judul "Alergi" cukup ditulis "Udang"
        return [b[len(judul) + 2:] if b.lower().startswith(f"{judul.lower()}: ") else b for b in baris]
    semua = [
        ("Keluhan utama", isian(s["keluhan_utama"])),
        ("Riwayat penyakit sekarang", isian(s["riwayat_penyakit_sekarang"])),
        ("Riwayat penyakit dahulu", isian(s["riwayat_penyakit_dahulu"])), ("Riwayat obat", isian(s["riwayat_obat"])),
        ("Alergi", isian(s["alergi"])), ("Riwayat keluarga dan sosial", isian(s["riwayat_keluarga_sosial"])),
        ("Tanda vital", isian(o["tanda_vital"])), ("Pemeriksaan fisik", isian(o["pemeriksaan_fisik"])),
        ("Diagnosis", [f"{d['nama']} ({d['jenis']})" + (f", ICD-10 {d['icd10_kode']}" if d["icd10_kode"] else "")
                       for d in soap["assessment"]["diagnosis"]]),
        ("Resep", [rx_line(r) for r in p["resep"]]),
        ("Pemeriksaan penunjang", [x["pemeriksaan"] + (f" ({x['alasan']})" if x.get("alasan") else "")
                                   for x in p["order_lab_penunjang"]]),
        ("Tindakan", isian(p["tindakan"])), ("Edukasi", isian(p["edukasi"])),
        ("Tindak lanjut", isian(p["tindak_lanjut"])), ("Rujukan", isian(p["rujukan"]))]
    return [(j, tanpa_ulang(j, b)) for j, b in semua if b]


def to_text(soap: dict, patient, doctor: str, approved_at: datetime, zone) -> str:
    """Teks polos untuk ditempel ke SIMRS. Nama dan No. RM di baris pertama supaya mudah dicocokkan."""
    waktu = approved_at.astimezone(zone).strftime("%d-%m-%Y %H:%M")
    baris = [f"Pasien: {patient.full_name} | No. RM: {patient.mrn} | Tgl lahir: {patient.birth_date:%d-%m-%Y}"]
    for judul, isi in sections(soap):
        baris += ["", f"{judul}:", *(f"- {b}" for b in isi)]
    return "\n".join([*baris, "", f"Disetujui {doctor}, {waktu}."])
