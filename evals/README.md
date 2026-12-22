# Evaluasi akurasi

Kasus uji untuk STT dan SOAP (pekerjaan A-07 sampai A-12). **Hanya data simulasi.** Jangan menaruh rekaman atau
transkrip pasien asli di sini.

## Isi

- `kasus/PU-001.toml` sampai `PU-050.toml`: 50 konsultasi simulasi poli umum, ditulis oleh Claude.
- `kasus.py`: format, pemuat, dan pemeriksa kunci jawaban. `tests/test_kasus.py` menjalankannya di CI.
- `lembar_tinjauan.py`: membuat lembar cetak untuk dokter pemeriksa.

**Semua kunci jawaban belum diperiksa dokter.** Angka akurasi baru dianggap sah setelah `tinjauan_dokter` diisi
`"disetujui"` pada kasus yang dipakai.

## Format kasus

| Kolom | Isi |
|---|---|
| `kesulitan` | Label kesulitan, mis. `angka`, `negasi`, `obat_mirip`, `perintah_selipan` |
| `bagian` | `pengembangan` boleh dipakai saat memperbaiki prompt. `uji` hanya untuk laporan akhir (A-12) |
| `tinjauan_dokter` | `belum` atau `disetujui` |
| `naskah` | Satu ucapan per baris, `S0: teks`. Dibaca saat merekam |
| `peran` | Peran tiap pembicara |
| `kunci.fakta` | Fakta penting. `ada = false` berarti disangkal |
| `kunci.tanda_vital`, `diagnosis`, `obat`, `pemeriksaan` | Kolom yang tidak ditulis berarti tidak diucapkan, jadi AI juga harus mengosongkannya |
| `kunci.tidak_boleh_muncul` | Kesalahan berbahaya pada kasus itu |
| `kunci.identitas` | Harus tersamar sebelum dikirim ke LLM |

Setiap jawaban membawa `bukti`, yaitu kutipan persis dari satu baris naskah. Kode ICD-10 adalah saran.

## Batasan

- Naskahnya pendek, sekitar satu sampai dua menit. Konsultasi asli lebih panjang dan lebih berantakan.
- Triase suara belum punya naskah sendiri.
- Aturan penyamaran nama ikut diperbaiki memakai naskah ini, jadi lulusnya uji identitas di sini bukan bukti untuk
  nama lain.

## Lembar untuk dokter

    python -m evals.lembar_tinjauan --jumlah 10 lembar.html

Buka di browser, lalu cetak atau simpan sebagai PDF.
