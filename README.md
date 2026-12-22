# Medasst — Asisten Dokter AI (prototipe MVP)

AI medical scribe: rekam percakapan → teks (dengan pemisahan pembicara) → identitas disamarkan →
Claude menyusun **draf** SOAP → cek otomatis → **dokter memeriksa, mengedit, dan menyetujui**.
Tidak ada yang tersimpan sebelum dokter menekan **Setujui & simpan**.

> ⚠️ Prototipe untuk uji coba. Bukan perangkat medis dan belum tervalidasi klinis. Jangan dipakai
> dengan data pasien nyata sebelum ada persetujuan pasien, kebijakan privasi (UU PDP), dan perjanjian
> pemrosesan data dengan penyedia API.

![Layar review dokter](docs/screenshots/review-desktop.png)


## Alur klinik lengkap (mode demo)

Setelah `run.bat` berjalan, buka http://127.0.0.1:8000/static/app/index.html untuk mencoba alur dari login sampai surat, per peran.
Data di sana fiktif dan hanya tersimpan di browser. Versi yang tersambung ke database
ada di http://127.0.0.1:8000/static/app/klinik.html. Rinciannya di [apps/web](apps/web/README.md). Prototipe lama tetap di http://127.0.0.1:8000.

## Alur (mengikuti rancangan "Cara Kerja Asisten Dokter AI")

| Tahap | Siapa | Di aplikasi |
|---|---|---|
| 0. Triase perawat *(tambahan MVP)* | Perawat + AI | Tab 1: perawat menyebut tanda vital & keluhan awal → Claude Haiku 5.5 mengisi tabel → perawat konfirmasi |
| 1. Rekam percakapan | Dokter | Tab 2: tombol Rekam / unggah audio / tempel transkrip |
| 2. Suara → teks | AI 1 (STT) | Deepgram nova-3 (bahasa Indonesia, diarization, keyterm) atau OpenAI `gpt-4o-transcribe-diarize`. Claude Haiku mengusulkan peran pembicara, dan pengguna **wajib mengonfirmasi** sebelum SOAP dibuat |
| 3. Identitas disamarkan | Sistem | `medasst/deid.py`: nama, NIK, No. RM, telepon, email, alamat, nama setelah sapaan (Pak/Bu…) → `[PASIEN]`, `[NIK]`, `[ALAMAT]`… |
| 4. AI membaca & memilah | AI 2 (Claude Sonnet 5.5) | `medasst/llm.py`: JSON terstruktur (skema di `schemas.py`), tiap isian punya kutipan bukti dan ID segmen |
| 5. Cek otomatis | Sistem | `medasst/evidence.py`: kutipan benar-benar ada di transkrip (isian tanpa bukti menahan persetujuan). `medasst/validators.py`: format dosis/aturan pakai, kode ICD-10 ada di daftar, obat vs riwayat alergi |
| 6. Dokter memeriksa & menyetujui | Dokter | Tab 3: transkrip di kiri, formulir di kanan. Garis kuning = diisi AI, hijau = diubah dokter. Semua isian ⚠ harus dicek sebelum tombol Setujui aktif |

Setelah disetujui, identitas asli dipasang kembali dan catatan disimpan ke `rekam_medis/` (JSON + Markdown,
termasuk riwayat perubahan dokter). Bisa diunduh sebagai Markdown/JSON atau dicetak ke PDF.

## Aturan keselamatan di prompt
- Hanya menulis yang diucapkan; tidak mengarang dosis atau diagnosis. Diagnosis yang tidak diucapkan dokter ditandai.
- Tidak jelas → `[perlu konfirmasi dokter]` + tanda ⚠. Tidak dibahas → dibiarkan kosong.
- Setiap isian disertai kutipan bukti dan tanda waktunya (klik bukti untuk melompat ke transkrip).
- Kode ICD-10 selalu berstatus **saran**.

## Persiapan (Windows)

1. Pasang **Python 3.11+** dari python.org (centang *Add python.exe to PATH*).
2. Buka folder ini, salin `.env.example` menjadi `.env`, lalu isi:
   - `ANTHROPIC_API_KEY` — dari https://console.anthropic.com (menu API Keys).
   - `DEEPGRAM_API_KEY` — dari https://console.deepgram.com (atau isi `OPENAI_API_KEY` dan set `STT_PROVIDER=openai`).
3. Klik dua kali `run.bat` (atau jalankan manual di bawah), lalu buka **http://127.0.0.1:8000**.

Manual:
```bat
py -3 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m uvicorn medasst.main:app --host 127.0.0.1 --port 8000
```

### Mode demo (tanpa API key)
Set `DEMO_MODE=true` di `.env`, jalankan ulang, lalu tekan setiap tombol proses tanpa mengisi rekaman. Mode ini hanya
memakai data dari `samples/` dan menolak masukan lain. Tanpa mode demo, kunci yang kosong menghasilkan galat.
`DEMO_MODE=auto` dari versi lama kini berarti `false`.

Jika hanya `ANTHROPIC_API_KEY` yang diisi, Anda bisa menempel transkrip teks (format `[00:07] S1: teks`) dan
Claude akan memprosesnya sungguhan.

## Istilah medis campuran (Indonesia/Inggris/Latin)
- `medasst/vocab.py` berisi daftar obat, istilah, dan singkatan resep (tdd, prn, a.c., p.c.…).
  Sebagian dikirim ke Deepgram sebagai *keyterm*, seluruhnya dipakai sebagai petunjuk ejaan untuk Claude.
- Tambahkan istilah khas klinik Anda di `vocab_custom.txt` (satu per baris).
- Untuk cek ICD-10 yang lengkap, taruh `icd10.csv` (kolom `kode,nama`) di folder ini. Tanpa file itu, dipakai daftar ringkas layanan primer.

## Layar klinik dengan database
Login, data pasien, rekaman, SOAP, surat, hak fitur, dashboard, dan laporan membutuhkan PostgreSQL.
Lihat [panduan PostgreSQL untuk Windows](docs/PANDUAN_POSTGRESQL.md). Setiap kali selesai `git pull`, jalankan
`siapkan-database.bat` lagi, lalu `run.bat`.

## Privasi
- Audio dikirim ke penyedia STT (Deepgram dipanggil dengan `mip_opt_out=true` agar tidak dipakai melatih model).
  Audio tidak bisa disamarkan sebelum transkripsi, jadi pilih penyedia dengan perjanjian pemrosesan data yang sesuai.
- Teks ke Claude sudah disamarkan; persis teks yang dikirim bisa dilihat di tab **Teks ke AI**.
  Untuk penggunaan nyata, minta *zero data retention* ke Anthropic dan penyedia STT.
- Server hanya berjalan lokal (`127.0.0.1`). Alur prototipe tidak memakai database;
  data hanya ditulis ke `rekam_medis/` setelah disetujui.
- `.env` dan `rekam_medis/` sudah ada di `.gitignore`, jangan di-commit.

## Struktur
```
medasst/
  main.py        API FastAPI (triase, transcribe, soap, check, approve)
  providers/     Deepgram, OpenAI, Claude; setiap panggilan mencatat model, token, durasi, biaya
  stt.py         pilih penyedia, ID segmen, parser transkrip teks
  deid.py        penyamaran & pemulihan identitas
  llm.py         prompt dan tugas untuk Claude
  evidence.py    verifikasi kutipan bukti (SAF-001)
  schemas.py     skema JSON triase & SOAP
  validators.py  cek otomatis tahap 5
  export.py      Markdown
  vocab.py       kosakata medis
  auth/          login, sesi, dan password (/api/v1/auth, halaman /masuk)
  db/            PostgreSQL: tabel, migrasi, isolasi tenant, cadangan (tidak dipakai alur prototipe)
  api/           endpoint /api/v1 untuk layar klinik (docs/KONTRAK_API.md)
  worker.py      antrean AI, masa simpan rekaman, pemberitahuan paket, pemeriksaan keamanan
  safety.py      aturan keselamatan SOAP
  usage.py       perhitungan dashboard; reports.py menulisnya ke Excel dan PPT
  security.py    aturan peringatan keamanan
  static/        halaman web (HTML/CSS/JS tanpa framework)
tests/           uji otomatis
samples/         transkrip & hasil contoh untuk mode demo
```

## Pengujian
```bat
pip install -r requirements-dev.txt
ruff check .
pytest
```
Uji database dilewati kecuali `TEST_PG_PASSWORD` berisi kata sandi `postgres`. CI selalu menjalankannya.
Uji tidak memanggil API sungguhan. Akurasi suara dan SOAP belum diukur (lihat `evals/`).

## Langkah berikutnya (belum ada di MVP)
Integrasi SIMRS/SATUSEHAT (FHIR), farmasi & billing BPJS (ICD-9-CM), evaluasi akurasi dengan rekaman nyata.
