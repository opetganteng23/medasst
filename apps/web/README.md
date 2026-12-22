# Medasst web

React, TypeScript, Vite, dan Tailwind. Layar R1: login, pendaftaran, antrean, triase, konsultasi, review SOAP, surat, admin RS, dan developer.

## Mencoba tanpa Node

Jalankan `run.bat` di akar repo, lalu buka http://127.0.0.1:8000/static/app/index.html dan pilih peran di bawah formulir login.
Buka dua tab untuk memainkan dua peran sekaligus: login berlaku per tab, datanya sama.

**Mode demo.** Semua data ada di browser itu saja, hasil AI adalah contoh, dan mikrofon tidak dipakai. Jangan isi data pasien asli.

## Memakai server dan database

http://127.0.0.1:8000/static/app/klinik.html memakai tampilan yang sama, tetapi datanya tersimpan di PostgreSQL. Siapkan database dan
akunnya dulu lewat `docs/PANDUAN_POSTGRESQL.md`, lalu `isi-simulasi.bat` untuk akun contoh.

Yang sudah tersambung: login, verifikasi dua langkah, password, pasien, kunjungan, triase, pengguna, poli, jadwal, paket, hak fitur,
log aktivitas, catatan SOAP beserta pemeriksaan keselamatan, persetujuan dan koreksi, surat, riwayat, ekspor rekam medis, serta
rekaman suara dan proses AI. Rekaman butuh mikrofon, dan browser hanya mengizinkannya di alamat https atau `127.0.0.1`. Suara dikirim
per 5 detik dan disimpan di perangkat sampai server memastikan semuanya utuh, jadi jaringan putus tidak menghilangkan rekaman.

Dashboard penggunaan dan keamanan, laporan Excel dan PowerPoint, tunda kunjungan, formulir kertas, serta penggabungan pasien ganda juga
sudah tersambung. Halaman ini tidak pernah beralih sendiri ke data demo saat server mati.

## Mengembangkan

```
npm ci
npm run dev        # server pengembangan
npm run build      # hasilnya ke medasst/static/app, ikut di-commit
npm test
npm run e2e        # mode demo, perlu npm run build lebih dulu
npm run e2e:server # klinik.html dengan server dan PostgreSQL, perlu TEST_PG_PASSWORD
```

- `src/api/types.ts`: kontrak dengan server, dijelaskan di `docs/KONTRAK_API.md`.
- `src/api/demo/`: server tiruan di browser. Role, status, dan hak fitur diperiksa di sana seperti di server sebenarnya.
- `src/features/`: layar per bagian.
- `VITE_API=http npm run dev` memakai server sebenarnya di port 8000.
