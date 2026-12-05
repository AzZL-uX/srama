"""Sinkron Garmin tanpa buka UI — untuk cron (cPanel Cron Jobs) atau backfill sejak awal.

  python -m srama.sync_job                 # inkremental: sejak aktivitas Garmin terakhir (+ margin)
  python -m srama.sync_job --all           # semua riwayat (bertahap per 90 hari), default mulai 2015-01-01
  python -m srama.sync_job --all --since 2019-06-01
  python -m srama.sync_job --wellness-days 30
"""
from __future__ import annotations

import argparse
import time
from datetime import date, datetime, timedelta

from . import garmin_sync
from .db import get_db, get_settings
from .metrics import recompute_loads


def _last_garmin_day(c) -> date | None:
    r = c.execute("SELECT MAX(day) d FROM activities WHERE source='garmin'").fetchone()
    return date.fromisoformat(r["d"]) if r and r["d"] else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Sinkron Garmin ke SRAMA")
    ap.add_argument("--all", action="store_true", help="ambil seluruh riwayat bertahap")
    ap.add_argument("--since", default="2015-01-01", help="tanggal awal untuk --all (YYYY-MM-DD)")
    ap.add_argument("--chunk", type=int, default=90, help="hari per permintaan untuk --all")
    ap.add_argument("--wellness-days", type=int, default=3, help="hari ke belakang untuk tidur/HRV/dll (maks 30)")
    ap.add_argument("--wellness-since", help="isi tidur/HRV/RHR/readiness mundur sampai tanggal ini (bertahap, bisa dilanjutkan)")
    ap.add_argument("--wellness-max", type=int, default=150, help="maks hari wellness lama yang diproses per jalan")
    ap.add_argument("--hist-limit", type=int, default=30, help="maks aktivitas yang diambil zona HR-nya per tahap")
    a = ap.parse_args(argv)

    c = get_db()
    s = get_settings(c)
    g = garmin_sync._client()
    total = 0
    if a.all:
        cur, today = datetime.strptime(a.since, "%Y-%m-%d").date(), date.today()
        while cur <= today:
            end = min(cur + timedelta(days=a.chunk - 1), today)
            n = garmin_sync.sync_activities(c, s, start=cur.isoformat(), end=end.isoformat(), hist_limit=a.hist_limit, g=g)
            total += n
            print(f"{cur} .. {end}: {n} aktivitas", flush=True)
            cur = end + timedelta(days=1)
            time.sleep(1)
        # zona HR untuk aktivitas lama yang belum punya (bertahap, aman diulang)
        garmin_sync._sync_hr_hist(c, g, s, limit=500)
    else:
        last = _last_garmin_day(c)
        days = 30 if last is None else max(3, (date.today() - last).days + 2)
        total = garmin_sync.sync_activities(c, s, days=days, hist_limit=a.hist_limit, g=g)
        print(f"inkremental {days} hari: {total} aktivitas")
    if a.wellness_days > 0:
        w = garmin_sync.sync_wellness(c, min(a.wellness_days, 30), g=g)
        print("wellness:", w)
    if a.wellness_since:
        print("wellness backfill:", garmin_sync.backfill_wellness(c, a.wellness_since, a.wellness_max, g=g))
    try:
        print("profil Garmin:", garmin_sync.sync_profile(c, g=g))
    except Exception as e:  # noqa: BLE001
        print("profil Garmin gagal:", type(e).__name__)
    print("hitung ulang load:", recompute_loads(c, get_settings(c)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
