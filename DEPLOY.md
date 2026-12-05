# Deploy SRAMA di cPanel (srama.anarta.id)

Prasyarat: domain `srama.anarta.id` sudah mengarah ke hosting dan HTTPS aktif (sudah).

## 1. Cek dulu fitur hosting
Di cPanel cari menu **Setup Python App** (atau "Application Manager"). Kalau tidak ada, shared hosting tidak bisa
menjalankan SRAMA; pakai VPS (lihat bagian akhir). Lihat juga versi Python yang ditawarkan: SRAMA dikembangkan
dan diuji di Python 3.12-3.13. Versi lebih lama belum diuji.

## 2. Buat aplikasi
- Python version: yang tertinggi (minimal 3.10)
- Application root: `srama-app` (di home, di luar public_html)
- Application URL: `srama.anarta.id`
- Application startup file: `passenger_wsgi.py`
- Application Entry point: `application`

## 3. Ambil kode
Aplikasi yang baru dibuat cPanel berisi berkas contoh (termasuk `passenger_wsgi.py` bawaan). Berkas SRAMA harus menimpanya.

**Repo privat (default):** unduh ZIP dari GitHub (Code > Download ZIP), unggah ke folder application root lewat
File Manager, lalu Extract. Pindahkan isi folder hasil ekstrak (yang berisi `passenger_wsgi.py`, `srama/`, `requirements.txt`)
ke application root dan timpa berkas yang sama. Jangan memasukkan token GitHub ke server tanpa perlu.

**Repo publik, atau memakai deploy key:** lewat Terminal cPanel/SSH:
```
git clone https://github.com/AzZL-uX/srama.git ~/srama-src
cp -a ~/srama-src/. ~/srama-app/
```

Pastikan di application root ada `passenger_wsgi.py` versi SRAMA (isinya `from srama.app import app` dan `ASGIMiddleware`).

## 4. Pasang paket
Di halaman Setup Python App: kolom "Configuration files" isi `requirements.txt`, klik **Run Pip Install**.
Atau di terminal, aktifkan venv (perintahnya ditampilkan di bagian atas halaman aplikasi) lalu:
```
pip install -r requirements.txt
```
Kalau `curl_cffi` gagal terpasang, SRAMA tetap jalan tetapi sinkron Garmin tidak (lihat bagian 7).

## 5. Atur sandi (WAJIB)
Di bagian **Environment variables** tambahkan:
- `SRAMA_PASSWORD` = sandi panjang (minimal 14 karakter, jangan dipakai di tempat lain)
Opsional: `SRAMA_SECRET` = string acak panjang untuk menandatangani cookie.
Tanpa `SRAMA_PASSWORD`, aplikasi menolak permintaan lewat proxy dengan pesan 503, jadi tidak akan terbuka tanpa sandi.

## 6. Jalankan
Klik **Restart**, lalu buka https://srama.anarta.id. Harus muncul halaman masuk. Setelah login:
1. Pengaturan: isi HR istirahat, HR maks, LTHR, simpan.
2. Impor FIT atau sinkron Garmin.

Data tersimpan di `~/.srama/srama.db` (di luar folder web). **Cadangkan file itu** secara berkala.

## 7. Garmin di server
Login Garmin butuh kode MFA interaktif, jadi jalankan sekali di terminal (venv aktif):
```
srama-garmin-login
```
Token tersimpan di `~/.garminconnect`. Kalau pemasangan `curl_cffi` gagal atau Garmin memblokir IP hosting,
alternatifnya: jalankan SRAMA di laptop untuk sinkron Garmin, dan impor file FIT ke server.
Catatan: database laptop dan server terpisah, jadi pilih salah satu sebagai data utama.

## Pemecahan masalah
- Halaman "Incomplete response" atau 503: lihat `stderr.log` di application root. Biasanya paket gagal terpasang.
- Perubahan kode tidak muncul: klik Restart (atau `touch tmp/restart.txt` di application root).
- Lupa sandi: ganti `SRAMA_PASSWORD` lalu Restart. Semua sesi lama otomatis tidak berlaku.
- Setelah memperbarui kode: unduh ZIP terbaru (atau `git pull` bila memakai git), timpa berkas, `pip install -r requirements.txt`, lalu Restart.

## Alternatif: VPS
Di VPS (mis. yang kamu punya): `pip install -e .`, set `SRAMA_PASSWORD`, `SRAMA_HOST=127.0.0.1`, jalankan `srama` di
belakang Nginx/Caddy dengan HTTPS, dan set `SRAMA_TRUST_PROXY=1` agar pembatas percobaan login memakai IP asli.

## Sinkron Garmin otomatis dan riwayat penuh

Garmin tidak punya push/realtime untuk aplikasi pribadi, jadi sinkron dilakukan berkala (polling).

- Riwayat penuh (sekali, di Terminal cPanel dalam virtualenv): `python -m srama.sync_job --all --since 2018-01-01`
  (bertahap per 90 hari; aman diulang bila terputus).
- Otomatis: cPanel -> Cron Jobs, tiap 30 menit:
  `*/30 * * * * /home/USER/virtualenv/srama-app/3.13/bin/python -m srama.sync_job >> /home/USER/srama-sync.log 2>&1`
  dengan `cd /home/USER/srama-app &&` di depan perintah. Mode inkremental hanya mengambil sejak aktivitas terakhir.

### Tanpa terminal
- Login Garmin: jalankan `python garmin_login.py` di komputer sendiri, unggah isi `~/.garminconnect` ke `/home/USER/.garminconnect/`.
- Riwayat penuh: buat satu cron sementara dengan perintah `cd /home/USER/srama-app && /home/USER/virtualenv/srama-app/3.13/bin/python run_sync.py --all --since 2018-01-01 >> /home/USER/srama-sync.log 2>&1`, lalu hapus setelah log selesai.
- Rutin: cron tiap 30 menit dengan `python run_sync.py` (tanpa argumen).

### Riwayat tidur/HRV/RHR/readiness dari awal
Tambahkan ke cron sinkron rutin: `run_sync.py --wellness-since 2019-12-01 --wellness-max 300`.
Tiap jalan memproses maksimal 300 hari ke belakang dan melanjutkan dari penanda terakhir; setelah mencapai tanggal itu, ia tidak melakukan apa-apa lagi.

### Rute serupa (koordinat awal/akhir)
Aktivitas lama belum punya koordinat. Setelah update kode, hapus `/home/USER/.srama-backfill-done` agar cron riwayat penuh
berjalan sekali lagi; koordinat ikut diperbarui tanpa menduplikasi data.
