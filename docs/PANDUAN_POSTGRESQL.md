# Panduan PostgreSQL untuk Windows

PostgreSQL adalah program yang menyimpan data Medasst: organisasi, RS, poli, pengguna, pasien, dan catatan medis. Panduan ini
untuk komputer sendiri dan data contoh. **Jangan memasukkan data pasien asli.**

Halaman prototipe lama tetap berjalan tanpa database. Halaman masuk (login) membutuhkannya.

## 1. Memasang (sekali saja)

1. Buka <https://www.enterprisedb.com/downloads/postgres-postgresql-downloads>, lalu unduh versi **18** untuk
   **Windows x86-64**.
2. Jalankan berkas yang diunduh. Klik **Next** dan biarkan semua pilihan bawaan.
3. Di layar **Password**, buat kata sandi lalu **catat**. Ini kata sandi untuk pengguna `postgres`.
4. Di layar **Port**, biarkan `5432`.
5. Di layar terakhir, hilangkan centang **Stack Builder**, lalu klik **Finish**.

pgAdmin, yaitu aplikasi untuk melihat isi database, ikut terpasang.

## 2. Menyiapkan database Medasst (sekali saja)

1. Buka folder `medasst`, lalu klik dua kali `siapkan-database.bat`.
2. Masukkan kata sandi `postgres` tadi. Ketikannya memang tidak terlihat.
3. Tunggu sampai muncul tulisan `Selesai. Database 'medasst' siap`.

Skrip ini membuat database, tabel, dan satu RS contoh. Pengaturannya disimpan di `.env`. Setelah `git pull` yang
membawa perubahan database, jalankan lagi. Data yang ada tidak hilang.

Lalu buat akun admin pertama:

1. Klik dua kali `buat-admin.bat`. Isi email, nama, dan password baru minimal 12 karakter.
2. Jalankan `run.bat`, lalu buka <http://127.0.0.1:8000/masuk>.

Untuk mencoba-coba, klik dua kali `isi-simulasi.bat`. Isinya satu RS contoh, dua poli, dan satu akun untuk setiap
role. Email dan password-nya tampil di jendela itu. Dashboard pemakaian diisi angka karangan untuk 60 hari terakhir.

Lupa password? Selama pengiriman email belum diatur, buat tautannya dari Command Prompt di folder `medasst`:

```
.venv\Scripts\python -m medasst.auth.cli tautan-reset
```

## 3. Menjalankan

PostgreSQL menyala otomatis bersama Windows, jadi tidak ada yang perlu dibuka setiap hari.

Bila ragu, tekan tombol Windows, ketik `services`, buka **Services**, lalu cari nama yang diawali `postgresql`. Statusnya
harus **Running**. Bila tidak, klik kanan lalu pilih **Start**.

## 4. Melihat isi data

1. Buka **pgAdmin 4** dari menu Start.
2. Di panel kiri, klik **Servers**, lalu **PostgreSQL 18**. Masukkan kata sandi `postgres`.
3. Buka **Databases**, **medasst**, **Schemas**, **public**, lalu **Tables**.
4. Klik kanan salah satu tabel, misalnya `units`, lalu pilih **View/Edit Data** dan **All Rows**.

Data yang terlihat di sini bisa diubah langsung, jadi lihat saja dan jangan menyunting. Pengguna `postgres` melihat data
semua RS. Aplikasi memakai pengguna lain yang hanya bisa melihat data RS yang sedang dipakai.

| Tabel | Isi |
|---|---|
| `organizations` | Pemilik RS atau klinik |
| `facilities` | RS atau klinik |
| `units` | Poli |
| `users` | Pengguna |
| `user_roles` | Peran pengguna, misalnya dokter di Poli Umum |
| `patients` | Pasien. NIK, telepon, dan alamat tersimpan terenkripsi |
| `encounters` | Kunjungan |
| `clinical_notes` | Catatan SOAP |
| `sessions` | Perangkat yang pernah masuk. Tokennya disimpan sebagai hash |

## 5. Mencadangkan

Klik dua kali `cadangkan-database.bat`. Hasilnya berkas `.dump` di folder `cadangan`. Salin ke tempat lain, misalnya hard
disk eksternal, karena cadangan di komputer yang sama ikut hilang bila komputernya rusak.

Berkas suara tidak ikut di dalam `.dump`. Rekaman yang belum dihapus otomatis ada di folder `rekaman`, sudah terenkripsi.

Simpan juga nilai `DATA_KEY` dari `.env` di tempat aman yang terpisah, misalnya pengelola password. NIK, telepon, dan
alamat pasien terkunci dengan nilai ini. Bila hilang, isinya tidak bisa dibuka lagi walaupun cadangannya ada.

Berkas `.dump` masih memuat nama dan data lain yang bisa dibaca. Jangan dikirim lewat chat atau diunggah ke GitHub.

## 6. Memulihkan cadangan

1. Seret berkas `.dump` dari folder `cadangan` ke atas `pulihkan-database.bat`.
2. Masukkan kata sandi `postgres`.
3. Periksa jumlah baris yang ditampilkan. Ketik `y` untuk memakainya, atau `t` untuk membatalkan.

Pemulihan selalu membuat database baru. Database lama tidak dihapus.

## Bila ada masalah

| Pesan | Yang dilakukan |
|---|---|
| `Kata sandi salah` | Jalankan lagi dengan kata sandi yang dibuat saat memasang |
| `Tidak bisa terhubung ke PostgreSQL` | Periksa layanannya di langkah 3 |
| `PostgreSQL minimal versi 15` | Pasang versi 18 |
| `pg_dump tidak ditemukan` | Pasang ulang dan biarkan **Command Line Tools** tercentang |

Bila tetap gagal, kirim tulisan di jendela hitamnya. Jangan kirim isi `.env`.
