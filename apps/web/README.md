# Medasst web

React, TypeScript, Vite, dan Tailwind. Layar R1: login, pendaftaran, antrean, triase, konsultasi, review SOAP, surat, admin RS, dan developer.

## Mencoba tanpa Node

Jalankan `run.bat` di akar repo, lalu buka http://127.0.0.1:8000/static/app/index.html dan pilih peran di bawah formulir login.
Buka dua tab untuk memainkan dua peran sekaligus: login berlaku per tab, datanya sama.

**Mode demo.** Semua data ada di browser itu saja, hasil AI adalah contoh, dan mikrofon tidak dipakai. Jangan isi data pasien asli.

## Mengembangkan

```
npm ci
npm run dev        # server pengembangan
npm run build      # hasilnya ke medasst/static/app, ikut di-commit
npm test
npm run e2e        # perlu npm run build lebih dulu
```

- `src/api/types.ts`: kontrak dengan server, dijelaskan di `docs/KONTRAK_API.md`.
- `src/api/demo/`: server tiruan di browser. Role, status, dan hak fitur diperiksa di sana seperti di server sebenarnya.
- `src/features/`: layar per bagian.
- `VITE_API=http npm run build` memakai server sebenarnya di `/api/v1`. Belum bisa dipakai sampai semua endpoint di kontrak tersedia.
