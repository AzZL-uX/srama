# CLAUDE.md — SRAMA

Baca `PROJECT_BRIEF.md` dulu. Pemilik: Beny (bukan developer; jelaskan singkat dan jujur, bahasa Indonesia).

## Stack
- Python + FastAPI (dibungkus `a2wsgi` untuk Passenger), SQLite di `~/.srama/srama.db`.
- Paket `srama/` (app, auth, db, garmin_sync, importers, metrics, performance, planner, sync_job). Tes di `tests/` (pytest).
- Entry produksi: `passenger_wsgi.py`. Lokal: perintah `srama`.

## Data sensitif — aturan keras
Ini aplikasi data kesehatan pribadi (tidur, HRV, HR, rute GPS) dan repo ini PUBLIK.
- Jangan commit: `*.db`, file FIT/GPX/data nyata, `.garminconnect`, token, `SRAMA_PASSWORD`, `SRAMA_SECRET`, `.env`, log. Data uji hanya sintetis (`tests/data`, `demo.py`).
- Jangan menaruh koordinat rumah/rute nyata atau info pribadi di kode, tes, atau dokumen.
- Jika `git status` menunjukkan file semacam itu, berhenti dan laporkan.
- Tanpa `SRAMA_PASSWORD` aplikasi harus menolak (503) lewat proxy. Jangan melemahkan perilaku ini.

## Aturan kerja
- Jalankan `pytest` sebelum commit. Perubahan kecil, satu topik per commit, pesan commit dalam bahasa Inggris.
- Dependensi baru harus masuk `requirements.txt` dan `pyproject.toml`, dan harus terpasang di shared hosting (hindari paket yang butuh kompilasi).

## Deploy
Manual di cPanel Setup Python App (lihat `DEPLOY.md`): tarik kode (`git pull` di `~/srama-src` lalu salin ke `~/srama-app`, atau ZIP), `pip install -r requirements.txt`, lalu **Restart** (`touch tmp/restart.txt`). Selain itu ada cron cPanel yang menarik `main` dan me-restart otomatis, jadi push ke `main` langsung tayang: pastikan tes hijau sebelum push.

## Sebelum selesai
Tes hijau, tidak ada rahasia/data di diff, perbarui `PROJECT_BRIEF.md` (Status dan Berikutnya).
