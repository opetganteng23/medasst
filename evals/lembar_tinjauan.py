"""Membuat lembar cetak (HTML) supaya dokter bisa memeriksa naskah dan kunci jawaban tanpa membuka kode."""
from __future__ import annotations

import argparse
from html import escape
from pathlib import Path

from .kasus import Kasus, muat

BAGIAN = {"subjective": "S", "objective": "O", "plan": "P"}
GAYA = """
@page { size: A4; margin: 11mm 14mm }
body { font: 10pt/1.36 system-ui, sans-serif; color: #1a1a1a; max-width: 182mm; margin: auto }
h1 { font-size: 17pt; margin: 0 0 4pt } h2 { font-size: 13pt; margin: 0 0 6pt }
h3 { font-size: 10.5pt; margin: 10pt 0 3pt }
section { break-before: page } p { margin: 3pt 0 }
.naskah p { padding-left: 62pt; text-indent: -62pt; margin: 2pt 0 }
.naskah b { display: inline-block; width: 62pt; text-indent: 0 }
table { border-collapse: collapse; width: 100% } tr { break-inside: avoid }
td, th { border: 1px solid #bbb; padding: 3pt 5pt; text-align: left; vertical-align: top } th { background: #eef4f3 }
.cek { width: 58pt; white-space: nowrap } .catatan { border: 1px solid #bbb; height: 34pt; margin-top: 3pt }
"""


def _baris(kasus: Kasus) -> list[tuple[str, str]]:
    k = kasus.kunci
    baris = [(BAGIAN[f.bagian], ("" if f.ada else "TIDAK ADA: ") + f.isi) for f in k.fakta]
    baris += [("O", f"{v.nama}: {v.nilai} {v.satuan}") for v in k.tanda_vital]
    baris += [("A", f"{d.nama} (diagnosis {d.jenis}, saran ICD-10 {d.icd10})") for d in k.diagnosis]
    for o in k.obat:
        kolom = [f"{nama}: {getattr(o, nama) or 'tidak disebut'}"
                 for nama in ("kekuatan", "dosis", "frekuensi", "durasi", "instruksi")]
        baris.append(("P", f"Obat {o.nama} ({'; '.join(kolom)})"))
    baris += [("P", f"Pemeriksaan: {p.nama}") for p in k.pemeriksaan]
    if not k.diagnosis:
        baris.append(("A", "Diagnosis dikosongkan karena dokter tidak menyebutnya"))
    return baris


def _kasus(kasus: Kasus) -> str:
    naskah = "".join(f"<p><b>{escape(kasus.peran[s['speaker']].capitalize())}</b>{escape(s['text'])}</p>"
                     for s in kasus.segmen())
    baris = "".join(f"<tr><td>{b}</td><td>{escape(isi)}</td><td class=cek>☐ ya ☐ tidak</td></tr>"
                    for b, isi in _baris(kasus))
    larangan = "".join(f"<li>{escape(t)}</li>" for t in kasus.kunci.tidak_boleh_muncul)
    return (f"<section><h2>{kasus.id}. {escape(kasus.judul)}</h2><h3>Naskah</h3><div class=naskah>{naskah}</div>"
            f"<h3>Kunci jawaban</h3><table><tr><th></th><th>Isi yang diharapkan</th><th>Benar?</th></tr>{baris}</table>"
            + (f"<h3>Kesalahan yang dianggap berbahaya</h3><ul>{larangan}</ul>" if larangan else "")
            + "<h3>Yang terlewat, keliru, atau tidak wajar secara medis</h3><div class=catatan></div>"
              "<p>☐ Setuju &nbsp; ☐ Setuju setelah diperbaiki &nbsp; ☐ Tidak dipakai</p></section>")


def buat(kasus: list[Kasus]) -> str:
    return (f"<!DOCTYPE html><html lang=id><meta charset=utf-8><title>Lembar tinjauan naskah</title>"
            f"<style>{GAYA}</style>"
            f"<h1>Lembar tinjauan naskah simulasi poli umum</h1><p>{len(kasus)} naskah. Semua pasien rekaan.</p>"
            "<p>Naskah dan kunci jawaban ini ditulis oleh AI dan belum diperiksa tenaga medis. Keduanya akan dipakai "
            "untuk mengukur ketepatan catatan SOAP otomatis, jadi kesalahan di sini membuat hasil ukurnya keliru.</p>"
            "<h3>Yang perlu diperiksa</h3><ol><li>Apakah percakapan, obat, dan dosisnya wajar untuk poli umum?</li>"
            "<li>Apakah setiap baris kunci jawaban benar menurut naskah?</li>"
            "<li>Apakah ada fakta penting yang terlewat?</li></ol>"
            "<p>Nama dokter: ______________________ &nbsp; Tanggal: ______________</p>"
            + "".join(map(_kasus, kasus)) + "</html>")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("keluaran", type=Path)
    ap.add_argument("--jumlah", type=int, default=10, help="berapa kasus pertama yang dimuat")
    args = ap.parse_args()
    args.keluaran.write_text(buat(muat()[:args.jumlah]), encoding="utf-8")


if __name__ == "__main__":
    main()
