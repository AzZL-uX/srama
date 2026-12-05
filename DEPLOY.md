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
Lewat Terminal cPanel atau SSH, di folder application root:
```
git clone https://github.com/AzZL-uX/srama .
```
Kalau folder tidak kosong, unggah zip dari GitHub (Code > Download ZIP) dan ekstrak di sana.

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
- Setelah memperbarui kode dari GitHub: `git pull`, `pip install -r requirements.txt`, lalu Restart.

## Alternatif: VPS
Di VPS (mis. yang kamu punya): `pip install -e .`, set `SRAMA_PASSWORD`, `SRAMA_HOST=127.0.0.1`, jalankan `srama` di
belakang Nginx/Caddy dengan HTTPS, dan set `SRAMA_TRUST_PROXY=1` agar pembatas percobaan login memakai IP asli.
