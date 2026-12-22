"""Laporan yang diunduh (MTS 10.6): Excel rinci, PPT executive summary, dan Excel keamanan.

Semua angka datang dari `usage.build()` dan `security.summary()`. Berkas ini hanya mengatur tampilannya.
"""
from __future__ import annotations

import io
from datetime import date, datetime
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from . import usage
from .usage import DITUTUP, HARI, KECIL, angka, change, persen, tanggal

WIB = ZoneInfo("Asia/Jakarta")
FONT = "Calibri"
TINTA, LEMBUT, GARIS, LATAR = "14212B", "51606D", "DDE5EA", "F2F6F6"
MERK, MERK_TUA, MERK_MUDA = "0C7C78", "083F3E", "E0F2F0"
BAIK, BURUK, AMBAR = "12693A", "B3261E", "B7791F"

# (kunci, label, satuan, arah yang baik: 1 naik, -1 turun, 0 netral)
KPI = (("registered", "Kunjungan terdaftar", "", 0), ("completed", "Kunjungan selesai", "", 0),
       ("recordings", "Konsultasi direkam", "", 0), ("ai_notes", "Draf SOAP disetujui", "", 1),
       ("active_users", "Pengguna aktif", "", 1), ("review_minutes", "Waktu sampai disetujui", " menit", -1),
       ("edited_percent", "Isian AI diubah dokter", "%", -1), ("failed_jobs", "Proses AI gagal", "", -1))
PRIVASI = (
    "Laporan ini hanya berisi angka gabungan. Tidak ada nama pasien, NIK, nomor rekam medis, rekaman, atau isi SOAP.",
    'Jumlah kunjungan 1 sampai 4 ditulis "<5". Tanda "*" berarti 5 atau lebih, tetapi disembunyikan supaya '
    'angka "<5" di dekatnya tidak bisa dihitung dari jumlahnya.',
    "Nilai tengah dan persentase dari kurang dari lima kunjungan tidak ditampilkan.",
    "Angka ini menggambarkan pemakaian aplikasi, bukan penilaian kinerja dokter atau mutu pelayanan.")
DEFINISI = (
    ("Kunjungan terdaftar", "Kunjungan yang didaftarkan di Medasst pada periode ini."),
    ("Kunjungan selesai", "Kunjungan yang catatannya sudah disetujui dokter pada periode ini."),
    ("Konsultasi direkam", "Rekaman konsultasi yang lengkap diterima server."),
    ("Draf SOAP disetujui", "Catatan dari draf AI yang sudah diperiksa dan disetujui dokter."),
    ("Pengguna aktif", "Akun yang memakai Medasst paling sedikit satu kali."),
    ("Waktu sampai disetujui", "Nilai tengah dari draf AI jadi sampai disetujui, termasuk waktu menunggu dokter."),
    ("Isian AI diubah dokter", "Bagian isian AI yang diubah atau dihapus sebelum disetujui."),
    ("Proses AI gagal", "Rekaman yang tidak menjadi draf setelah dicoba ulang. Isian manual tetap bisa dipakai."),
    ("Pemakaian fitur", "Rekaman konsultasi, rekaman triase, dan surat yang dibuat."),
    ("Disalin ke SIMRS", "Dihitung dari tombol salin. Medasst tidak tahu apakah sudah tersimpan di SIMRS."),
    ("Periode sebelumnya", "Rentang sama panjang tepat sebelum periode ini."))


def cakupan(d: dict) -> str:
    return " · ".join(filter(None, (d["scope"]["facility"], d["scope"]["unit"] or "Semua poli")))


def periode(d: dict) -> str:
    return tanggal(d["from"]) if d["from"] == d["to"] else f"{tanggal(d['from'])} sampai {tanggal(d['to'])}"


def filename(d: dict, awalan: str, ekstensi: str) -> str:
    return f"{awalan}-medasst-{d['from']}-sd-{d['to']}.{ekstensi}"


def _waktu(t: datetime) -> str:
    return f"{tanggal(t.astimezone(WIB).date())} pukul {t.astimezone(WIB):%H.%M} WIB"


# ---------- Excel ----------
_ISI = {w: PatternFill("solid", fgColor=w) for w in (MERK, LATAR, MERK_MUDA)}
_TEPI = Border(bottom=Side(style="thin", color=GARIS))


def _sel(ws, baris: int, kolom: int, v, **gaya):
    c = ws.cell(baris, kolom)
    if v is None:
        v = "-"
    c.value = v
    if isinstance(v, str):
        c.data_type = "s"       # teks yang diawali '=' tidak boleh dijalankan sebagai rumus
    c.font = Font(name=FONT, size=gaya.get("size", 11), bold=gaya.get("bold", False), color=gaya.get("color", TINTA))
    if isinstance(v, int | float):
        c.number_format = gaya.get("format") or ("#,##0" if isinstance(v, int) else "#,##0.0")
        c.alignment = Alignment(horizontal="right", vertical="top")
    elif isinstance(v, date):
        c.number_format, c.alignment = "dd-mm-yyyy", Alignment(horizontal="right", vertical="top")
    else:
        kanan = v in (KECIL, DITUTUP, "-")
        c.alignment = Alignment(horizontal="right" if kanan else "left", vertical="top", wrap_text=True)
    return c


class Lembar:
    def __init__(self, wb: Workbook, nama: str, judul: str, keterangan: str):
        self.ws = wb.create_sheet(nama)
        self.ws.sheet_view.showGridLines = False
        _sel(self.ws, 1, 1, judul, size=14, bold=True, color=MERK_TUA).alignment = Alignment(wrap_text=False)
        _sel(self.ws, 2, 1, keterangan, color=LEMBUT).alignment = Alignment(wrap_text=False)
        self.baris = 4

    def tabel(self, kepala: list[str], isi: list[list], lebar: list[int] | None = None, format: dict | None = None,
              utama: bool = True) -> None:
        ws = self.ws
        for i, k in enumerate(kepala, 1):
            c = _sel(ws, self.baris, i, k, bold=True, color="FFFFFF")
            kanan = isi and i <= len(isi[0]) and isinstance(isi[0][i - 1], int | float | date)
            c.fill = _ISI[MERK]
            c.alignment = Alignment(horizontal="right" if kanan else "left", vertical="center", wrap_text=True)
        awal = self.baris
        for n, baris in enumerate(isi or [["Belum ada data pada periode ini."]], 1):
            for i, v in enumerate(baris, 1):
                c = _sel(ws, awal + n, i, v, format=(format or {}).get(i))
                c.border = _TEPI
                if n % 2 == 0:
                    c.fill = _ISI[LATAR]
        if utama:
            ws.freeze_panes = ws.cell(awal + 1, 1)
            if isi:
                ws.auto_filter.ref = f"A{awal}:{get_column_letter(len(kepala))}{awal + len(isi)}"
        for i, w in enumerate(lebar or [], 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        self.baris = awal + max(len(isi), 1) + 3

    def judul(self, teks: str) -> None:
        _sel(self.ws, self.baris - 1, 1, teks, bold=True, color=MERK_TUA).alignment = Alignment(wrap_text=False)


def _simpan(wb: Workbook) -> bytes:
    del wb["Sheet"]
    for ws in wb.worksheets:
        ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def usage_xlsx(d: dict) -> bytes:
    wb = Workbook()
    ket = f"{cakupan(d)} · {periode(d)} · data per {_waktu(d['updated_at'])}"
    k, lalu = d["kpi"], d["kpi_previous"]

    ls = Lembar(wb, "Ringkasan", "Ringkasan penggunaan", ket)
    ls.tabel(["Indikator", "Periode ini", "Periode sebelumnya", "Perubahan"],
             [[f"{label} (menit)" if satuan == " menit" else f"{label} (%)" if satuan == "%" else label, k[x], lalu[x],
               change(k[x], lalu[x])] for x, label, satuan, _ in KPI],
             [38, 18, 20, 16], {4: "+0%;-0%;0%"})
    if d["previous_empty"]:
        ls.judul("Tidak ada data periode lalu.")
        ls.baris += 1
    ls.tabel(["Poin utama"], [[x] for x in d["highlights"]], utama=False)
    ls.tabel(["Rekomendasi", "Dasar"], [[x["action"], x["basis"]] for x in d["recommendations"]] or
             [["Tidak ada tindakan yang mendesak pada periode ini.", ""]], utama=False)
    for r in range(ls.ws.max_row + 1):     # kalimat panjang melebar ke kolom kosong di kanannya
        if r > 13 and ls.ws.cell(r, 3).value is None and ls.ws.cell(r, 1).value and ls.ws.cell(r, 2).value is None:
            ls.ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
            ls.ws.row_dimensions[r].height = 16 * (1 + len(ls.ws.cell(r, 1).value) // 85)
        elif r > 13 and ls.ws.cell(r, 2).value:
            ls.ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=4)
            a, b = (len(str(ls.ws.cell(r, i).value)) for i in (1, 2))
            ls.ws.row_dimensions[r].height = 16 * (1 + max(a // 36, b // 50))

    t = d["trend"]
    ls = Lembar(wb, "Tren", f"Tren per {t['unit']}", ket)
    ls.tabel([t["unit"].capitalize(), "Kunjungan terdaftar", "Pemakaian fitur", "SOAP disetujui"],
             [list(x) for x in zip(t["labels"], t["registered"], t["used"], t["approved"], strict=True)],
             [18, 22, 20, 18])

    ls = Lembar(wb, "Per Poli", "Penggunaan per poli", ket)
    ls.tabel(["Rumah sakit", "Poli", "Kunjungan", "Pemakaian fitur", "SOAP disetujui", "Pengguna aktif",
              "Waktu sampai disetujui (menit)", "Proses AI gagal"],
             [[x["facility"]["name"], x["unit"]["name"], x["encounters"], x["used"], x["ai_notes"], x["active_users"],
               x["review_minutes"], x["failed"]] for x in d["by_unit"]], [26, 22, 13, 16, 16, 16, 20, 16])

    ls = Lembar(wb, "Pemakaian Fitur", "Pemakaian tiap fitur", ket)
    paket = {x["feature"]: x for x in d["packages"]}
    ls.tabel(["Fitur", "Jumlah pakai", "Pengguna", "Kuota bulan ini", "Terpakai bulan ini", "Berlaku sampai"],
             [[f["name"], f["count"], f["users"], *(((paket.get(f["feature"]) or {}).get(q)) for q in
                                                    ("quota", "quota_used")), f["ends_on"]] for f in d["features"]],
             [38, 15, 12, 17, 19, 17])

    ls = Lembar(wb, "Traffic", "Jam sibuk: kunjungan terdaftar", ket)
    jam = [f"{j:02d}" for j in range(24)]
    ls.tabel(["Hari", *jam], [[HARI[i], *b] for i, b in enumerate(d["traffic"]["registered"])], [12, *[5.5] * 24])
    ls.judul("Pemakaian fitur")
    ls.tabel(["Hari", *jam], [[HARI[i], *b] for i, b in enumerate(d["traffic"]["used"])], utama=False)

    ls = Lembar(wb, "Alur", "Alur dari hulu ke hilir", ket)
    ls.tabel(["Fitur", "Tahap", "Jumlah"], [[f["name"], st["label"], st["count"]] for f in d["features"]
                                            for st in f["stages"]], [40, 26, 12])
    ls.judul("Alasan berhenti")
    ls.tabel(["Alasan", "Kode", "Jumlah"], [[x["reason"], x["code"], x["count"]] for x in d["errors"]] or
             [["Tidak ada proses yang gagal.", "", 0]], utama=False)

    ls = Lembar(wb, "Mutu AI", "Mutu dan kelancaran AI", ket)
    ls.tabel(["Indikator", "Nilai"], [
        ["Isian AI yang diubah atau dihapus dokter (%)", k["edited_percent"]],
        ["Waktu sampai disetujui, nilai tengah (menit)", k["review_minutes"]],
        ["Waktu menyusun draf SOAP, nilai tengah (menit)", d["processing_minutes"]],
        ["Proses AI gagal", k["failed_jobs"]]], [50, 14])

    ls = Lembar(wb, "Definisi dan Privasi", "Definisi dan privasi", ket)
    ls.tabel(["Istilah", "Arti"], [list(x) for x in DEFINISI] + [["Privasi", x] for x in PRIVASI], [28, 100])

    if d["scope"]["developer"]:
        _biaya(wb, d, ket)
    return _simpan(wb)


def _biaya(wb: Workbook, d: dict, ket: str) -> None:
    ls = Lembar(wb, "Biaya", "Biaya layanan AI (perkiraan)", ket)
    rp = usage.settings.usd_idr
    ls.tabel(["Rumah sakit", "Poli", "Tugas", "Penyedia", "Model", "Panggilan", "Tanpa tarif", "Menit audio",
              "Token masuk", "Token keluar", "Biaya (USD)", *(["Biaya (Rp)"] if rp else [])],
             [[x["facility"], x["unit"], x["task"], x["provider"], x["model"], x["calls"], x["unpriced"],
               x["audio_minutes"], x["input_tokens"], x["output_tokens"], x["cost_usd"],
               *([usage.rupiah(x["cost_usd"])] if rp else [])] for x in d["calls"]],
             [24, 18, 10, 12, 24, 11, 11, 12, 13, 13, 13, 14], {11: "0.0000"})
    ls.tabel(["Ringkasan", "USD"], [["Total", d["cost_usd"]],
                                    ["Rata-rata per rekaman yang selesai", d["cost_per_encounter_usd"]]],
             format={2: "0.0000"}, utama=False)
    ls = Lembar(wb, "Antar-RS", "Perbandingan rumah sakit", ket)
    ls.tabel(["Rumah sakit", "Kunjungan", "Pemakaian fitur", "SOAP disetujui", "Proses AI gagal", "Biaya AI (USD)"],
             [[x["facility"], x["encounters"], x["used"], x["ai_notes"], x["failed"], x["cost_usd"]]
              for x in d["by_facility"]], [30, 13, 17, 16, 17, 16], {6: "0.0000"})


def security_xlsx(d: dict) -> bytes:
    wb = Workbook()
    ket = f"{d['scope']} · {periode(d)} · data per {_waktu(d['updated_at'])}"
    ls = Lembar(wb, "Ringkasan", "Ringkasan keamanan", ket)
    ls.tabel(["Indikator", "Jumlah"], [[x["label"], x["count"]] for x in d["indicators"]], [58, 12])
    ls = Lembar(wb, "Peringatan", "Peringatan dan tindak lanjut", ket)
    ls.tabel(["Waktu", "Tingkat", "Peringatan", "Rumah sakit", "Status", "Tindak lanjut", "Ditangani oleh"],
             [[_waktu(a["at"]), a["severity"], a["title"], (a["facility"] or {}).get("name"),
               STATUS[a["status"]], a["note"], a["handled_by"]] for a in d["alerts"]], [30, 10, 60, 24, 16, 40, 24])
    return _simpan(wb)


STATUS = {"new": "Baru", "checking": "Diperiksa", "resolved": "Selesai", "not_an_issue": "Bukan masalah"}


# ---------- PPT ----------
def _rgb(hex_: str) -> RGBColor:
    return RGBColor.from_string(hex_)


class Dek:
    def __init__(self, d: dict):
        self.d, self.p = d, Presentation()
        self.p.slide_width, self.p.slide_height = Inches(13.333), Inches(7.5)
        self.p.core_properties.title = f"Executive summary Medasst, {cakupan(d)}"
        self.p.core_properties.author = "Medasst"
        # Posisi dan gaya judul diatur di layout, jadi sama di semua slide dan bisa diubah sekali di PowerPoint.
        self.layout = self.p.slide_layouts[5]
        for ph in list(self.layout.placeholders):
            if ph.placeholder_format.type == 1:
                ph.left, ph.top, ph.width, ph.height = Inches(.6), Inches(.4), Inches(12.1), Inches(.75)
                tf = ph.text_frame
                tf.vertical_anchor, tf.word_wrap = MSO_ANCHOR.MIDDLE, True
            else:
                ph._element.getparent().remove(ph._element)
        self.no = 0

    def slide(self, judul: str, sub: str = ""):
        s = self.p.slides.add_slide(self.layout)
        self.no += 1
        s.shapes.title.text_frame.text = judul
        r = s.shapes.title.text_frame.paragraphs[0]
        r.alignment = PP_ALIGN.LEFT
        self._gaya(r.runs[0], 28, True, MERK_TUA)
        s.shapes.title.text_frame.margin_left = 0
        if sub:
            self.teks(s, sub, .6, 1.12, 12.1, .4, 14, LEMBUT)
        self.teks(s, f"Medasst · {cakupan(self.d)} · {periode(self.d)}", .6, 7.0, 10.5, .3, 10, LEMBUT)
        self.teks(s, str(self.no), 11.7, 7.0, 1.03, .3, 10, LEMBUT, rata=PP_ALIGN.RIGHT)
        return s

    def _gaya(self, run, ukuran, tebal=False, warna=TINTA) -> None:
        run.font.name, run.font.size, run.font.bold = FONT, Pt(ukuran), tebal
        run.font.color.rgb = _rgb(warna)

    def teks(self, s, isi, x, y, w, h, ukuran=14, warna=TINTA, tebal=False, rata=PP_ALIGN.LEFT, jarak=0,
             tengah=False):
        """`isi` berupa teks atau daftar paragraf."""
        tf = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)).text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        if tengah:
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        for i, t in enumerate([isi] if isinstance(isi, str) else isi):
            par = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            par.alignment, par.space_after = rata, Pt(jarak)
            for bagian in t if isinstance(t, list) else [(t, tebal, warna)]:
                r = par.add_run()
                r.text = bagian[0]
                self._gaya(r, ukuran, bagian[1], bagian[2])

    def kotak(self, s, x, y, w, h, isi=LATAR):
        b = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
        b.adjustments[0] = .06 / min(w, h)
        b.fill.solid()
        b.fill.fore_color.rgb = _rgb(isi)
        b.line.fill.background()
        b.shadow.inherit = False

    def grafik(self, s, jenis, label, deret: list[tuple[str, list]], x, y, w, h, judul="") -> bool:
        """Grafik asli PowerPoint. Angka tersamar tidak digambar."""
        nilai = [[v if isinstance(v, int | float) else None for v in vs] for _, vs in deret]
        if judul:
            self.teks(s, judul, x, y, w, .35, 14, MERK_TUA, True)
            y, h = y + .4, h - .4
        if not any(v for vs in nilai for v in vs):
            self.kotak(s, x, y, w, h)
            self.teks(s, 'Belum ada angka yang bisa digambar. Jumlah 1 sampai 4 ditulis "<5".', x + .4, y, w - .8, h,
                      14, LEMBUT, rata=PP_ALIGN.CENTER, tengah=True)
            return False
        data = CategoryChartData()
        data.categories = label
        for (nama, _), vs in zip(deret, nilai, strict=True):
            data.add_series(nama, vs)
        c = s.shapes.add_chart(jenis, Inches(x), Inches(y), Inches(w), Inches(h), data).chart
        c.font.size, c.font.name, c.font.color.rgb = Pt(11), FONT, _rgb(LEMBUT)
        c.has_title, c.has_legend = False, len(deret) > 1
        if c.has_legend:
            c.legend.position, c.legend.include_in_layout = XL_LEGEND_POSITION.TOP, False
        c.value_axis.major_gridlines.format.line.color.rgb = _rgb(GARIS)
        c.value_axis.format.line.fill.background()
        c.value_axis.tick_labels.number_format, c.value_axis.tick_labels.number_format_is_linked = "#,##0", False
        c.value_axis.minimum_scale = 0
        c.category_axis.format.line.color.rgb = _rgb(GARIS)
        for i, seri in enumerate(c.plots[0].series):
            warna = _rgb((MERK, AMBAR, LEMBUT)[i])
            if jenis == XL_CHART_TYPE.LINE:
                seri.smooth, seri.format.line.width = False, Pt(2.25)
                seri.format.line.color.rgb = warna
            else:
                seri.format.fill.solid()
                seri.format.fill.fore_color.rgb = warna
        if jenis != XL_CHART_TYPE.LINE:
            c.plots[0].gap_width = 60
            if len(deret) == 1 and len(label) <= 14:
                c.plots[0].has_data_labels = True
                c.plots[0].data_labels.number_format = "#,##0;;"
                c.plots[0].data_labels.number_format_is_linked = False
        if jenis == XL_CHART_TYPE.BAR_CLUSTERED:
            c.category_axis.reverse_order = True
            c.value_axis.visible = False
            c.value_axis.has_major_gridlines = False
        return True

    def tabel(self, s, kepala, isi, x, y, w, lebar, ukuran=12):
        baris = [kepala, *isi]
        t = s.shapes.add_table(len(baris), len(kepala), Inches(x), Inches(y), Inches(w), Inches(.38 * len(baris))).table
        for i, bagian in enumerate(lebar):
            t.columns[i].width = Inches(w * bagian / sum(lebar))
        for r, isi_baris in enumerate(baris):
            t.rows[r].height = Inches(.38)
            for i, v in enumerate(isi_baris):
                c = t.cell(r, i)
                c.fill.solid()
                c.fill.fore_color.rgb = _rgb(MERK if r == 0 else LATAR if r % 2 == 0 else "FFFFFF")
                c.vertical_anchor = MSO_ANCHOR.MIDDLE
                c.margin_top = c.margin_bottom = Inches(.03)
                par = c.text_frame.paragraphs[0]
                par.alignment = PP_ALIGN.LEFT if i == 0 else PP_ALIGN.RIGHT
                run = par.add_run()
                run.text = v if isinstance(v, str) else angka(v) if v is not None else "-"
                self._gaya(run, ukuran, r == 0, "FFFFFF" if r == 0 else TINTA)


def _nilai(v, satuan: str) -> str:
    return "-" if v is None else angka(v) + (satuan if not isinstance(v, str) else "")


def _delta(d: dict, kunci: str, arah: int) -> tuple[str, str]:
    """Teks perubahan dan warnanya, sesuai arti indikatornya."""
    if d["previous_empty"]:
        return "tidak ada data periode lalu", LEMBUT
    beda = change(d["kpi"][kunci], d["kpi_previous"][kunci])
    if beda is None or round(beda * 100) == 0:
        return f"periode lalu {_nilai(d['kpi_previous'][kunci], '')}", LEMBUT
    warna = LEMBUT if not arah else BAIK if (beda > 0) == (arah > 0) else BURUK
    return f"{'naik' if beda > 0 else 'turun'} {persen(beda)} dari periode lalu", warna


def usage_pptx(d: dict, keamanan: dict | None = None) -> bytes:
    dek = Dek(d)
    _sampul(dek, d)
    s = dek.slide("Ringkasan eksekutif")
    for i, (k, label, satuan, arah) in enumerate(KPI):
        x, y = .6 + (i % 4) * 3.06, 1.35 + (i // 4) * 1.6
        dek.kotak(s, x, y, 2.9, 1.45)
        dek.teks(s, label, x + .18, y + .13, 2.6, .3, 12, LEMBUT)
        dek.teks(s, _nilai(d["kpi"][k], satuan), x + .18, y + .42, 2.6, .6, 28, MERK_TUA, True)
        teks, warna = _delta(d, k, arah)
        dek.teks(s, teks, x + .18, y + 1.08, 2.6, .28, 11, warna)
    dek.kotak(s, .6, 4.65, 12.08, 2.2, MERK_MUDA)
    dek.teks(s, "Poin utama", .85, 4.78, 11.6, .3, 14, MERK_TUA, True)
    dek.teks(s, d["highlights"], .85, 5.12, 11.6, 1.7, 12, jarak=2)

    t = d["trend"]
    s = dek.slide(f"Tren per {t['unit']}", _judul_tren(d))
    dek.grafik(s, XL_CHART_TYPE.LINE if len(t["labels"]) > 1 else XL_CHART_TYPE.COLUMN_CLUSTERED, t["labels"],
               [("Kunjungan terdaftar", t["registered"]), ("Pemakaian fitur", t["used"]),
                ("SOAP disetujui", t["approved"])], .6, 1.6, 12.1, 5.2)

    _poli(dek, d)
    s = dek.slide("Pemakaian fitur", _judul_fitur(d))
    fitur = sorted((f for f in d["features"] if not f["feature"].startswith("core.")), key=lambda f: -_urut(f["count"]))
    dek.grafik(s, XL_CHART_TYPE.BAR_CLUSTERED, [f["name"] for f in fitur] or ["-"],
               [("Jumlah pakai", [f["count"] for f in fitur] or [0])], .6, 1.6, 5.9, 5.1, "Jumlah pakai")
    dek.tabel(s, ["Fitur", "Pakai", "Pengguna", "Berlaku sampai"],
              [[f["name"], f["count"], f["users"], tanggal(f["ends_on"]) if f["ends_on"] else "-"]
               for f in fitur[:10]] or [["Belum ada fitur berbayar", "-", "-", "-"]], 6.9, 2.0, 5.8, [5, 2, 2.2, 3])

    s = dek.slide("Jam sibuk", _judul_ramai(d))
    tr = d["traffic"]
    dek.grafik(s, XL_CHART_TYPE.COLUMN_CLUSTERED, [f"{j:02d}" for j in range(24)],
               [("Kunjungan", tr["by_hour"])], .6, 1.6, 7.3, 5.2, "Kunjungan per jam")
    dek.grafik(s, XL_CHART_TYPE.COLUMN_CLUSTERED, list(HARI), [("Kunjungan", tr["by_weekday"])], 8.2, 1.6, 4.5, 5.2,
               "Kunjungan per hari")

    s = dek.slide("Alur SOAP otomatis", "Jumlah di tiap tahap, dari persetujuan pasien sampai disalin ke SIMRS")
    alur = next((f for f in d["features"] if f["feature"] == "scribe.soap"), None)
    tahap = alur["stages"] if alur else []
    dek.grafik(s, XL_CHART_TYPE.BAR_CLUSTERED, [x["label"] for x in tahap] or ["-"],
               [("Jumlah", [x["count"] for x in tahap] or [0])], .6, 1.6, 7.6, 5.2)
    for i, (label, v, satuan) in enumerate((
            ("Menyusun draf, nilai tengah", d["processing_minutes"], " menit"),
            ("Draf jadi sampai disetujui, nilai tengah", d["kpi"]["review_minutes"], " menit"),
            ("Proses AI gagal", d["kpi"]["failed_jobs"], ""))):
        dek.kotak(s, 8.6, 1.6 + i * 1.75, 4.08, 1.55)
        dek.teks(s, label, 8.8, 1.75 + i * 1.75, 3.7, .3, 12, LEMBUT)
        dek.teks(s, _nilai(v, satuan), 8.8, 2.1 + i * 1.75, 3.7, .7, 28, MERK_TUA, True)

    _mutu(dek, d, keamanan)
    s = dek.slide("Rekomendasi", "Disusun dengan aturan tetap dari angka laporan ini, bukan oleh AI")
    saran = d["recommendations"] or [{"action": "Tidak ada tindakan yang mendesak",
                                      "basis": "Tidak ada angka yang melewati batas pada periode ini."}]
    for i, x in enumerate(saran):
        y = 1.65 + i * .88
        dek.kotak(s, .6, y, 12.08, .78)
        dek.teks(s, str(i + 1), .75, y, .5, .78, 20, MERK, True, PP_ALIGN.CENTER, tengah=True)
        dek.teks(s, [[(x["action"], True, TINTA)], [(x["basis"], False, LEMBUT)]], 1.4, y, 11.1, .78, 14, tengah=True)

    s = dek.slide("Catatan data dan privasi", f"Data per {_waktu(d['updated_at'])}")
    dek.teks(s, [[(f"{a}: ", True, TINTA), (b, False, TINTA)] for a, b in DEFINISI], .6, 1.65, 7.3, 5.2, 12, jarak=5)
    dek.kotak(s, 8.3, 1.6, 4.38, 5.2, MERK_MUDA)
    dek.teks(s, "Privasi", 8.55, 1.75, 3.9, .3, 14, MERK_TUA, True)
    dek.teks(s, list(PRIVASI), 8.55, 2.15, 3.9, 4.5, 12, jarak=8)
    out = io.BytesIO()
    dek.p.save(out)
    return out.getvalue()


def _sampul(dek: Dek, d: dict) -> None:
    s = dek.p.slides.add_slide(dek.layout)
    dek.no += 1
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = _rgb(MERK_TUA)
    j = s.shapes.title
    j.left, j.top, j.width, j.height = Inches(.9), Inches(2.1), Inches(11.5), Inches(1.0)
    j.text_frame.text, j.text_frame.margin_left = "Executive summary Medasst", 0
    j.text_frame.paragraphs[0].alignment = PP_ALIGN.LEFT
    dek._gaya(j.text_frame.paragraphs[0].runs[0], 44, True, "FFFFFF")
    dek.teks(s, cakupan(d), .9, 3.2, 11.5, .5, 24, "FFFFFF")
    dek.teks(s, periode(d), .9, 3.8, 11.5, .5, 20, MERK_MUDA)
    dek.teks(s, f"Dibuat {_waktu(d['updated_at'])}", .9, 6.5, 11.5, .4, 12, MERK_MUDA)


def _urut(n) -> float:
    return n if isinstance(n, int) else 2.5


def _judul_tren(d: dict) -> str:
    tersamar = any(isinstance(x, str) for k in ("registered", "used", "approved") for x in d["trend"][k])
    return d["highlights"][0] + (' Garis terputus berarti angkanya disamarkan.' if tersamar else "")


def _judul_fitur(d: dict) -> str:
    f = [x for x in d["features"] if not x["feature"].startswith("core.") and x["count"]]
    if not f:
        return "Belum ada fitur berbayar yang dipakai pada periode ini"
    atas = max(f, key=lambda x: _urut(x["count"]))
    return f"Paling sering dipakai: {atas['name']} ({angka(atas['count'])})"


def _judul_ramai(d: dict) -> str:
    r = usage.busiest(d)
    if not r:
        return "Belum ada jam yang menonjol"
    disamarkan = [h for h, n in zip(HARI, d["traffic"]["by_weekday"], strict=True) if isinstance(n, str)]
    catatan = f". Tidak digambar karena disamarkan: {', '.join(disamarkan)}" if disamarkan else ""
    return f"Tersibuk: {r[0]} pukul {r[1]:02d}.00, {angka(r[2])} kunjungan{catatan}"


def _poli(dek: Dek, d: dict) -> None:
    poli = d["by_unit"]
    if len(poli) == 1:      # pilot satu poli: tidak ada yang dibandingkan, jadi dipakai angka per minggu
        s = dek.slide("Perbandingan antar-minggu", f"Hanya {poli[0]['unit']['name']} yang memakai Medasst")
        m = d["weekly"]
        dek.grafik(s, XL_CHART_TYPE.COLUMN_CLUSTERED, m["labels"],
                   [("Kunjungan terdaftar", m["registered"]), ("SOAP disetujui", m["approved"])], .6, 1.6, 12.1, 5.2)
        return
    urut = sorted(poli, key=lambda x: -_urut(x["encounters"]))
    s = dek.slide("Perbandingan poli", f"{len(poli)} poli" + (", 10 terbesar ditampilkan" if len(poli) > 10 else ""))
    urut = urut[:10]
    dek.grafik(s, XL_CHART_TYPE.BAR_CLUSTERED, [x["unit"]["name"] for x in urut] or ["-"],
               [("Kunjungan", [x["encounters"] for x in urut] or [0])], .6, 1.6, 5.3, 5.2, "Kunjungan terdaftar")
    dek.tabel(s, ["Poli", "Kunjungan", "Pemakaian", "SOAP disetujui", "Pengguna"],
              [[x["unit"]["name"], x["encounters"], x["used"], x["ai_notes"], x["active_users"]] for x in urut],
              6.3, 2.0, 6.4, [4, 2.2, 2.2, 2.8, 2.1])


def _mutu(dek: Dek, d: dict, keamanan: dict | None) -> None:
    s = dek.slide("Mutu dan keamanan", "Koreksi dokter, proses yang gagal, dan peringatan")
    aman = next((f for f in d["features"] if f["feature"] == "core.safety"), None)
    tahap = {x["key"]: x["count"] for x in aman["stages"]} if aman else {}
    kartu = [("Isian AI diubah dokter", _nilai(d["kpi"]["edited_percent"], "%")),
             ("Peringatan keselamatan muncul", angka(tahap.get("shown", 0))),
             ("Dilanjutkan dengan alasan", angka(tahap.get("resolved", 0)))]
    for i, (label, v) in enumerate(kartu):
        dek.kotak(s, .6 + i * 4.09, 1.6, 3.9, 1.4)
        dek.teks(s, label, .8 + i * 4.09, 1.74, 3.5, .3, 12, LEMBUT)
        dek.teks(s, v, .8 + i * 4.09, 2.08, 3.5, .7, 28, MERK_TUA, True)
    dek.teks(s, "Penyebab proses AI gagal", .6, 3.3, 5.8, .35, 14, MERK_TUA, True)
    dek.tabel(s, ["Penyebab", "Jumlah"], [[x["reason"], x["count"]] for x in d["errors"][:6]] or
              [["Tidak ada proses yang gagal", 0]], .6, 3.75, 5.85, [5, 1.3])
    dek.teks(s, "Keamanan", 6.85, 3.3, 5.8, .35, 14, MERK_TUA, True)
    dek.tabel(s, ["Indikator", "Jumlah"], [[x["label"], x["count"]] for x in keamanan["indicators"][:7]] if keamanan
              else [["Buka dashboard keamanan untuk rinciannya", "-"]], 6.85, 3.75, 5.85, [5, 1.3])
