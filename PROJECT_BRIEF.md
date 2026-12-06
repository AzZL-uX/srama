# PROJECT_BRIEF — SRAMA

Terakhir diperbarui: 2026-12-07

1. **Apa ini** — Aplikasi latihan pribadi: dashboard kesehatan (tidur, HRV, RHR, Body Battery, readiness), beban CTL/ATL/TSB, kalender, workout builder, rencana menuju lomba, rute GPX, zona Z1-Z7 dan polarisasi.
2. **Untuk siapa** — Hanya Beny (satu pengguna, login dengan satu sandi).
3. **Tier** — B (aplikasi kecil: Python + SQLite).
4. **Stack** — Python, FastAPI + a2wsgi, SQLite, garminconnect + curl_cffi, fitparse, defusedxml.
5. **Hosting** — srama.anarta.id di cPanel Setup Python App, akun `anartaid`, IP 103.125.180.18 (bersama Alhazen, hackme, email). Repo PUBLIK: `AzZL-uX/srama`. Bisa juga jalan lokal di laptop (Windows, `srama`).
6. **Deploy** — manual: tarik kode, `pip install -r requirements.txt`, Restart. Sinkron Garmin lewat cron `*/30` memakai `sync_job` atau `run_sync.py`. Belum ada auto-pull (belum dikonfirmasi).
7. **Rahasia (tidak di repo)** — env `SRAMA_PASSWORD` (wajib), `SRAMA_SECRET`; data `~/.srama/srama.db`; token Garmin `~/.garminconnect`.
8. **Status** — Commit fc94e15: Totals Z1-Z7, ringkasan kalender mingguan + wellness, rute serupa, parameter pemulihan di plan builder. Tes ada untuk auth, load, performance.
9. **Berikutnya / risiko**
   - Repo publik tetapi isinya aplikasi data kesehatan: jadikan privat atau pindah ke VPS.
   - Database server dan laptop terpisah: tetapkan satu sebagai data utama dan cadangkan `srama.db` berkala.
   - Pertimbangkan auto-deploy (cron `git pull` + restart) atau pindah ke Oracle VPS.
   - Pindahkan repo ke organisasi `AnARta-ID`.
