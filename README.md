# SRAMA

Aplikasi latihan pribadi berbasis web (jalan lokal di laptop). Menggabungkan fitur yang kamu sorot:

| Fitur | Di mana |
|---|---|
| Dashboard kesehatan (tidur, HRV, resting HR, Body Battery, Readiness, stres) | tab **Kesehatan** dan **Ringkasan** |
| Analisis beban jangka panjang yang bisa diatur (CTL / ATL / TSB) | tab **Beban**, parameter di **Pengaturan** |
| Kalender, workout builder, pembuat rencana menuju lomba | tab **Kalender** dan **Rencana** |
| Courses / rute GPX (peta, profil elevasi, unduh) | tab **Rute** |
| Tidak wajib jam Garmin | impor file FIT/GPX dari jam apa pun (Coros dll) |

Sumber data awal: **Garmin** (sinkron langsung) dan **Coros** (impor file FIT).

## Pasang (Windows, PowerShell)
```powershell
# ekstrak zip ke D:\Tools\srama, lalu:
cd D:\Tools\srama
python -m venv .venv
.venv\Scripts\pip install -e .
.venv\Scripts\srama
```
Buka http://127.0.0.1:8765 di browser.

- Login Garmin: kalau `garmin-mcp-lite-login` sudah pernah kamu jalankan, token di `C:\Users\<nama>\.garminconnect` dipakai bersama, tidak perlu login lagi.
  Kalau belum: `.venv\Scripts\srama-garmin-login`.
- Data tersimpan di `~/.srama/srama.db` (SQLite, bisa dicadangkan dengan menyalin file itu).
- Coba tampilan dengan data palsu tanpa menyentuh data aslimu:
  ```powershell
  $env:SRAMA_DB="$HOME\.srama\demo.db"
  .venv\Scripts\srama-demo
  .venv\Scripts\srama
  ```

## Langkah pertama
1. **Pengaturan**: isi HR istirahat dan LTHR (HR ambang). Ini menentukan perhitungan load. Nilai bawaan hanya tebakan.
2. **Pengaturan, Sinkron Garmin** (mis. 60 hari). Aktivitas dan data wellness masuk.
3. **Coros**: ekspor aktivitas sebagai `.fit` dari Coros Training Hub / aplikasi, lalu impor di Pengaturan.
4. **Rencana**: isi lomba (mis. YKC10K 10 Jan 2027, BTS 70K 6 Nov 2027), Pratinjau, lalu Simpan ke Kalender.

## Batasan yang jujur
- Garmin tidak punya API resmi untuk individu. Sinkron memakai `python-garminconnect` (tidak resmi), jadi bisa putus bila Garmin mengubah login.
- Parser data wellness Garmin ditulis dari struktur respons yang diketahui tapi **belum diuji dengan akun asli**. Tiap metrik diambil terpisah; bila ada yang kosong, laporan kegagalannya muncul di notifikasi setelah sinkron.
- Impor FIT belum diuji dengan file Coros asli. Bila ada file yang gagal, kirim pesan errornya.
- Coros belum punya sinkron langsung (belum ada jalur API individu yang saya verifikasi).
- Generator rencana berbasis aturan sederhana (base, build, peak, taper) dan bukan pengganti pelatih. Edit semua workout sesuai kondisimu.
- Load berbasis HR (mirip hrTSS), bukan daya. Angka CTL/ATL tidak sama persis dengan Garmin, Intervals.icu, atau TrainingPeaks.
- Peta memakai tile OpenStreetMap (butuh internet); Chart.js dan Leaflet sudah disertakan lokal.
- Untuk akses dari HP di jaringan rumah: jalankan dengan `SRAMA_HOST=0.0.0.0` (tanpa login, jadi hanya di jaringan tepercaya).

## Cara menghitung load dan fitness
- **Load HR = HRSS** (TRIMP Banister eksponensial, dinormalisasi: 1 jam di LTHR = 100). Memakai histogram HR bila ada (FIT, zona Garmin), kalau tidak HR rata-rata. Koefisien pria (0,64/1,92) atau wanita (0,86/1,67), diatur di Pengaturan. Tanpa HR: jam x load default per jam.
- **CTL/ATL/TSB:** konstanta 42 dan 7 hari, bisa diubah. Default gaya Intervals.icu: `nilai += (load - nilai) / konstanta`. Pilihan eksponensial murni (`e^(-1/konstanta)`) ada di Pengaturan. TSB = CTL kemarin - ATL kemarin.
- Rumus Intervals.icu yang persis tidak bisa saya verifikasi dari kodenya; deskripsi di atas berdasar dokumentasi dan forum publiknya, jadi selisih kecil dengan akunmu mungkin muncul.
- Bonus elevasi per 100 m (lari/hiking) bersifat tambahan SRAMA dan bisa dibuat 0 di Pengaturan bila ingin murni HRSS (HR sudah ikut naik saat menanjak).
- Rujukan: Banister dkk. 1975; Morton, Fitz-Clarke, Banister 1990 (J Appl Physiol 69:1171); Edwards 1993; Lucia 2003; Swain dan Leutholtz 1997; Daniels dan Gilbert 1979.

## Fitur performa (tab Performa)
Terinspirasi COROS EvoLab, tetapi dihitung dari data apa pun (Garmin, impor FIT dari COROS/jam lain). Semuanya **estimasi**.
- **VO2max/VDOT dan prediksi lomba** (5K, 10K, half, maraton): dari pace dan HR lari 20-100 menit dalam 6 minggu terakhir (rumus Daniels-Gilbert). Akurasi kasar, sekitar ±10%. Bisa dikalibrasi dari hasil lomba nyata (kotak "Hitung dari lomba") atau diisi manual di Pengaturan. Prediksi berlaku untuk lari datar; trail dan ultra jauh lebih lambat.
- **Distribusi zona HR**: menit per zona per minggu, berdasarkan LTHR. File FIT memberi histogram HR per detik (akurat). Dari Garmin, SRAMA mengambil waktu-per-zona Garmin (kasar). Aktivitas tanpa keduanya dihitung dari HR rata-rata (ditandai di layar).
- **Waktu pemulihan**: antrean beban sesi (0,4 jam per poin load, maks 72 jam per sesi). Bukan sensor tubuh; utamakan HRV/tidur bila bertentangan.
- **Rasio beban (ATL/CTL) dan ramp CTL per minggu**: hanya gambaran pola beban. Konsep ACWR (rasio akut:kronis) dikritik di literatur (mis. Impellizzeri dkk. 2020/2021), jadi jangan dipakai memprediksi cedera.
- Belum ada: Stamina dan Training Effect per sesi (butuh data per detik dan model fisiologi), prediksi memakai pace ber-grade.

## Login dan keamanan
- **Lokal (default):** tanpa sandi, hanya bisa diakses dari komputer itu sendiri (`127.0.0.1`).
- **Untuk domain/internet:** wajib atur sandi sebelum dijalankan.
  PowerShell: `$env:SRAMA_PASSWORD="sandi-panjang-kamu"` lalu `srama`.
  Semua halaman dan `/api` lalu butuh login (cookie sesi 14 hari, `HttpOnly`, `SameSite=Strict`, `Secure` di HTTPS).
- Tanpa sandi, aplikasi menolak permintaan yang datang lewat reverse proxy (503) dan menolak start bila `SRAMA_HOST` bukan localhost.
- Salah sandi 5 kali dari satu alamat mengunci login 5 menit. Mengganti sandi mencabut semua sesi lama.
- Di belakang proxy (mis. cPanel/Passenger/Nginx): set `SRAMA_TRUST_PROXY=1` agar pembatas percobaan memakai IP asli.
- Upload dibatasi 25 MB per file, GPX diparse dengan `defusedxml`.
- Pasang HTTPS (AutoSSL/Let's Encrypt) sebelum dipakai lewat internet, supaya sandi tidak terkirim polos.

## Tes
`pip install pytest httpx` lalu `pytest -q`.

## Catatan nama
Aplikasi ini awalnya bernama TrainLab. Jika `~/.trainlab/trainlab.db` sudah ada dan `~/.srama/srama.db` belum, SRAMA otomatis memakai file lama itu supaya data tidak hilang.
