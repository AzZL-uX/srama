"""Garmin Connect sync via python-garminconnect (unofficial). Login once with `srama-garmin-login`."""
from __future__ import annotations

import json
import os
import time
from datetime import date, timedelta
from getpass import getpass

from .metrics import activity_load

TOKEN_DIR = os.path.expanduser(os.environ.get("GARMINTOKENS", "~/.garminconnect"))


def login_cli() -> None:
    from garminconnect import Garmin

    email = os.environ.get("GARMIN_EMAIL") or input("Garmin email: ")
    pw = os.environ.get("GARMIN_PASSWORD") or getpass("Garmin password: ")
    g = Garmin(email, pw, prompt_mfa=lambda: input("MFA code: ").strip())
    g.login(TOKEN_DIR)
    print("OK - tokens saved in", TOKEN_DIR)


def _client():
    from garminconnect import Garmin

    g = Garmin()
    g.login(TOKEN_DIR)
    return g


def _first(v, *path):
    for k in path:
        if v is None:
            return None
        if isinstance(v, list):
            v = v[0] if v else None
        v = v.get(k) if isinstance(v, dict) else None
    return v


def sync_activities(c, s: dict, days: int = 30, start: str | None = None, end: str | None = None,
                    hist_limit: int = 30, g=None) -> int:
    g = g or _client()
    start = start or (date.today() - timedelta(days=days)).isoformat()
    acts = g.get_activities_by_date(start, end or date.today().isoformat())
    n = 0
    for a in acts:
        row = {
            "source": "garmin", "ext_id": str(a.get("activityId")),
            "start_time": a.get("startTimeLocal"), "day": (a.get("startTimeLocal") or "")[:10],
            "sport": (a.get("activityType") or {}).get("typeKey"), "name": a.get("activityName"),
            "distance_m": a.get("distance"), "duration_s": a.get("duration"),
            "elev_gain_m": a.get("elevationGain"), "avg_hr": a.get("averageHR"),
            "max_hr": a.get("maxHR"), "calories": a.get("calories"),
            "start_lat": a.get("startLatitude"), "start_lon": a.get("startLongitude"),
            "end_lat": a.get("endLatitude"), "end_lon": a.get("endLongitude"),
        }
        if not row["start_time"]:
            continue
        row["load"] = activity_load(row, s)
        c.execute(
            """INSERT INTO activities(source,ext_id,start_time,day,sport,name,distance_m,duration_s,elev_gain_m,avg_hr,max_hr,calories,load,start_lat,start_lon,end_lat,end_lon)
               VALUES(:source,:ext_id,:start_time,:day,:sport,:name,:distance_m,:duration_s,:elev_gain_m,:avg_hr,:max_hr,:calories,:load,:start_lat,:start_lon,:end_lat,:end_lon)
               ON CONFLICT(source,ext_id) DO UPDATE SET name=excluded.name, load=excluded.load,
               start_lat=excluded.start_lat, start_lon=excluded.start_lon, end_lat=excluded.end_lat, end_lon=excluded.end_lon,
               distance_m=excluded.distance_m, duration_s=excluded.duration_s, elev_gain_m=excluded.elev_gain_m,
               avg_hr=excluded.avg_hr, max_hr=excluded.max_hr, calories=excluded.calories""",
            row,
        )
        n += 1
    c.commit()
    _sync_hr_hist(c, g, s, hist_limit)
    return n


def _zones_to_hist(zones) -> dict | None:
    """Zona Garmin -> histogram kasar {bpm: detik}: tiap zona ditaruh di titik tengah rentangnya."""
    if not isinstance(zones, list):
        return None
    zs = sorted((z for z in zones if z.get("zoneLowBoundary") is not None), key=lambda z: z.get("zoneNumber", 0))
    hist: dict[str, float] = {}
    for i, z in enumerate(zs):
        sec = z.get("secsInZone") or 0
        if sec <= 0:
            continue
        low = float(z["zoneLowBoundary"])
        nxt = float(zs[i + 1]["zoneLowBoundary"]) if i + 1 < len(zs) else low + 10
        key = str(round((low + nxt) / 2))
        hist[key] = hist.get(key, 0) + float(sec)
    return hist or None


def _sync_hr_hist(c, g, s: dict, limit: int = 30) -> None:
    """Best-effort: ambil waktu-per-zona Garmin untuk aktivitas baru yang belum punya histogram HR."""
    rows = c.execute("SELECT id, ext_id FROM activities WHERE source='garmin' AND hr_hist IS NULL AND avg_hr IS NOT NULL "
                     "ORDER BY start_time DESC LIMIT ?", (limit,)).fetchall()
    for r in rows:
        try:
            h = _zones_to_hist(g.get_activity_hr_in_timezones(r["ext_id"]))
        except Exception:  # noqa: BLE001
            continue  # coba lagi di sinkron berikutnya
        c.execute("UPDATE activities SET hr_hist=? WHERE id=?", (json.dumps(h) if h else "{}", r["id"]))
        a = c.execute("SELECT sport,duration_s,avg_hr,elev_gain_m,hr_hist FROM activities WHERE id=?", (r["id"],)).fetchone()
        c.execute("UPDATE activities SET load=? WHERE id=?", (activity_load(dict(a), s), r["id"]))  # load ikut histogram
    c.commit()


WELLNESS_COLS = ["sleep_s", "sleep_score", "hrv", "hrv_status", "rhr", "bb_high", "bb_low", "readiness", "stress", "steps"]


def _wellness_day(g, d: str, errors: list[str]) -> dict:
    """Ambil semua metrik harian untuk satu tanggal; tiap metrik terpisah agar satu gagal tidak menghilangkan yang lain."""
    r: dict = {"day": d, "source": "garmin"}

    def tryit(label, fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            errors.append(f"{d} {label}: {type(e).__name__}")

    def sl():
        x = g.get_sleep_data(d)
        dto = (x or {}).get("dailySleepDTO") or {}
        r["sleep_s"] = dto.get("sleepTimeSeconds")
        r["sleep_score"] = _first(dto, "sleepScores", "overall", "value")

    def hv():
        x = g.get_hrv_data(d) or {}
        r["hrv"] = _first(x, "hrvSummary", "lastNightAvg")
        r["hrv_status"] = _first(x, "hrvSummary", "status")

    def rh():
        x = g.get_rhr_day(d) or {}
        r["rhr"] = _first(x, "allMetrics", "metricsMap", "WELLNESS_RESTING_HEART_RATE", "value")

    def bb():
        x = g.get_body_battery(d, d) or []
        vals = [p[1] for p in (_first(x, "bodyBatteryValuesArray") or []) if len(p) > 1 and p[1] is not None]
        if vals:
            r["bb_high"], r["bb_low"] = max(vals), min(vals)

    def tr():
        x = g.get_training_readiness(d) or []
        r["readiness"] = _first(x, "score")

    def st():
        x = g.get_stress_data(d) or {}
        r["stress"] = x.get("avgStressLevel")

    def sp():
        x = g.get_user_summary(d) or {}
        r["steps"] = x.get("totalSteps")

    for label, fn in (("sleep", sl), ("hrv", hv), ("rhr", rh), ("bb", bb), ("readiness", tr), ("stress", st), ("steps", sp)):
        tryit(label, fn)
        time.sleep(0.15)
    return r


def _save_wellness(c, r: dict) -> bool:
    if not any(r.get(k) is not None for k in WELLNESS_COLS):
        return False
    for k in WELLNESS_COLS:
        r.setdefault(k, None)
    c.execute(
        f"INSERT OR REPLACE INTO wellness(day,source,{','.join(WELLNESS_COLS)}) "
        f"VALUES(:day,:source,{','.join(':' + k for k in WELLNESS_COLS)})", r)
    return True


def sync_wellness(c, days: int = 14, g=None) -> dict:
    g = g or _client()
    ok = 0
    errors: list[str] = []
    for i in range(days):
        d = (date.today() - timedelta(days=i)).isoformat()
        ok += _save_wellness(c, _wellness_day(g, d, errors))
    c.commit()
    return {"days_saved": ok, "errors": errors[:20]}


def backfill_wellness(c, since: str, max_days: int = 150, g=None) -> dict:
    """Isi tidur/HRV/RHR/dll mundur dari sekarang sampai `since`, bertahap dan bisa dilanjutkan.
    Penanda kemajuan disimpan di tabel kv ('wellness_done_to' = hari paling lama yang sudah diproses)."""
    g = g or _client()
    c.execute("CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT)")
    r = c.execute("SELECT v FROM kv WHERE k='wellness_done_to'").fetchone()
    cur = date.fromisoformat(r["v"]) if r else date.today() - timedelta(days=30)
    floor = date.fromisoformat(since)
    errors: list[str] = []
    saved = done = bad_streak = 0
    while cur > floor and done < max_days:
        d = cur - timedelta(days=1)
        errs: list[str] = []
        row = _wellness_day(g, d.isoformat(), errs)
        if len(errs) >= 6 and not any(row.get(k) is not None for k in WELLNESS_COLS):
            bad_streak += 1  # kemungkinan dibatasi (429) atau token bermasalah — hentikan, lanjut di giliran berikutnya
            if bad_streak >= 5:
                errors.append("berhenti: terlalu banyak kegagalan beruntun, akan dilanjutkan otomatis")
                break
            continue
        bad_streak = 0
        errors.extend(errs[:2])
        saved += _save_wellness(c, row)
        cur = d
        done += 1
        c.execute("INSERT OR REPLACE INTO kv(k,v) VALUES('wellness_done_to',?)", (cur.isoformat(),))
        c.commit()
    return {"days_processed": done, "days_saved": saved, "reached": cur.isoformat(), "target": since, "errors": errors[:10]}


def _num(v):
    try:
        v = float(v)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def _find(obj, *keys):
    """Cari nilai angka pertama untuk salah satu `keys` di struktur JSON bersarang (dict/list)."""
    if isinstance(obj, dict):
        for k in keys:
            if _num(obj.get(k)) is not None:
                return _num(obj.get(k))
        for v in obj.values():
            r = _find(v, *keys)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _find(v, *keys)
            if r is not None:
                return r
    return None


def sync_profile(c, g=None) -> dict:
    """Ambil metrik profil dari Garmin (LTHR, HR maks, VO2max, prediksi lomba, RHR). Best-effort: tiap bagian terpisah.
    Disimpan di kv['garmin_profile']; bila setting garmin_auto=1, LTHR/HR maks/HR istirahat ikut diperbarui."""
    from .db import get_settings

    g = g or _client()
    prof: dict = {}
    notes: list[str] = []

    def part(label, fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            notes.append(f"{label}: {type(e).__name__}")

    def lt():
        x = g.get_lactate_threshold(latest=True) or {}
        sh = x.get("speed_and_heart_rate") or {}
        prof["lthr"] = _num(sh.get("heartRate"))
        prof["lt_speed"] = _num(sh.get("speed"))

    def zones():
        x = g.get_heart_rate_zones() or []
        pick = None
        for z in x if isinstance(x, list) else []:
            if str(z.get("sport", "")).upper() in ("RUNNING", "DEFAULT") and _num(z.get("maxHeartRateUsed")):
                if pick is None or str(z.get("sport", "")).upper() == "RUNNING":
                    pick = z
        if pick:
            prof["max_hr"] = _num(pick.get("maxHeartRateUsed"))
            prof.setdefault("lthr", _num(pick.get("lactateThresholdHeartRateUsed")))
            prof["rest_hr_garmin"] = _num(pick.get("restingHeartRateUsed"))

    def race():
        x = g.get_race_predictions() or {}
        for k, name in (("time5K", "5k"), ("time10K", "10k"), ("timeHalfMarathon", "half"), ("timeMarathon", "marathon")):
            prof["pred_" + name] = _num(x.get(k))

    def vo2():
        x = g.get_max_metrics_latest() if hasattr(g, "get_max_metrics_latest") else g.get_max_metrics(date.today().isoformat())
        prof["vo2max"] = _find((x or {}), "vo2MaxPreciseValue", "vo2MaxValue")

    def prs():
        x = g.get_personal_record()
        items = x if isinstance(x, list) else (x or {}).get("personalRecords") or []
        out = {}
        for it in items:
            tid = it.get("typeId")
            if tid in (1, 2, 3, 4, 5, 6, 7, 8, 9) and _num(it.get("value")):
                out[str(tid)] = {"value": _num(it["value"]), "activity_id": it.get("activityId"), "name": it.get("activityName"),
                                 "date": (it.get("actStartDateTimeInGMTFormatted") or "")[:10], "sport": it.get("activityType")}
        prof["prs"] = out

    part("lthr", lt)
    part("prs", prs)
    part("zones", zones)
    part("race", race)
    part("vo2max", vo2)
    r = c.execute("SELECT AVG(rhr) a, COUNT(rhr) n FROM wellness WHERE rhr IS NOT NULL AND day>=?",
                  ((date.today() - timedelta(days=14)).isoformat(),)).fetchone()
    if r and r["n"] and r["n"] >= 5:
        prof["rest_hr"] = round(r["a"])
    prof = {k: v for k, v in prof.items() if v not in (None, {})}
    prof["updated"] = date.today().isoformat()
    c.execute("INSERT OR REPLACE INTO kv(k,v) VALUES('garmin_profile',?)", (json.dumps(prof),))
    applied = {}
    if get_settings(c).get("garmin_auto"):
        for key in ("lthr", "max_hr", "rest_hr"):
            if prof.get(key):
                c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, json.dumps(float(prof[key]))))
                applied[key] = prof[key]
    c.commit()
    return {"profile": prof, "applied": applied, "errors": notes}


def _down(seq, n):
    if len(seq) <= n:
        return list(range(len(seq)))
    step = len(seq) / n
    return [int(i * step) for i in range(n)]


def fetch_activity_detail(c, ext_id: str, g=None, refresh: bool = False) -> dict:
    """Detail aktivitas Garmin (ringkasan, split per km, kurva HR/pace/elevasi, jalur GPS). Di-cache di activity_detail."""
    if not refresh:
        r = c.execute("SELECT json FROM activity_detail WHERE ext_id=?", (str(ext_id),)).fetchone()
        if r:
            return json.loads(r["json"])
    g = g or _client()
    out: dict = {"summary": {}, "splits": [], "series": {}, "track": []}
    try:
        a = g.get_activity(str(ext_id)) or {}
        sd = a.get("summaryDTO") or {}
        keys = ["distance", "duration", "movingDuration", "elevationGain", "elevationLoss", "averageSpeed", "maxSpeed",
                "averageHR", "maxHR", "averageRunCadence", "maxRunCadence", "calories", "aerobicTrainingEffect",
                "anaerobicTrainingEffect", "activityTrainingLoad", "averagePower", "maxPower", "minTemperature",
                "maxTemperature", "minElevation", "maxElevation", "strideLength", "avgGroundContactTime",
                "avgVerticalOscillation", "vO2MaxValue"]
        out["summary"] = {k: sd.get(k) for k in keys if sd.get(k) is not None}
        out["summary"]["name"] = a.get("activityName")
        out["summary"]["type"] = (a.get("activityTypeDTO") or {}).get("typeKey")
        out["summary"]["start"] = sd.get("startTimeLocal")
    except Exception as e:  # noqa: BLE001
        out["summary_error"] = type(e).__name__
    try:
        sp = g.get_activity_splits(str(ext_id)) or {}
        for i, lap in enumerate(sp.get("lapDTOs") or []):
            d = lap.get("distance") or 0
            sec = lap.get("duration") or 0
            out["splits"].append({"n": i + 1, "km": round(d / 1000, 2), "time_s": round(sec),
                                  "pace": round(sec / (d / 1000)) if d > 50 else None,
                                  "hr": lap.get("averageHR"), "gain": lap.get("elevationGain"), "loss": lap.get("elevationLoss")})
    except Exception as e:  # noqa: BLE001
        out["splits_error"] = type(e).__name__
    try:
        dt = g.get_activity_details(str(ext_id), maxchart=1500, maxpoly=2000) or {}
        idx = {d.get("key"): d.get("metricsIndex") for d in dt.get("metricDescriptors") or []}
        rows = [m.get("metrics") or [] for m in dt.get("activityDetailMetrics") or []]

        def col(key):
            i = idx.get(key)
            return [(r[i] if i is not None and i < len(r) else None) for r in rows]

        dist, hr, spd, ele, cad = col("sumDistance"), col("directHeartRate"), col("directSpeed"), col("directElevation"), col("directRunCadence")
        sel = _down(dist, 300)
        pace = lambda v: round(1000 / v) if v and v > 0.3 else None  # noqa: E731
        out["series"] = {"km": [round((dist[i] or 0) / 1000, 3) for i in sel], "hr": [hr[i] for i in sel],
                         "pace": [pace(spd[i]) for i in sel], "ele": [ele[i] for i in sel], "cad": [cad[i] for i in sel]}
        poly = (dt.get("geoPolylineDTO") or {}).get("polyline") or []
        out["track"] = [[round(p["lat"], 5), round(p["lon"], 5)] for p in (poly[i] for i in _down(poly, 500))
                        if p.get("lat") is not None and p.get("lon") is not None]
    except Exception as e:  # noqa: BLE001
        out["series_error"] = type(e).__name__
    if out["summary"] or out["series"].get("km"):
        c.execute("INSERT OR REPLACE INTO activity_detail(ext_id,json,fetched) VALUES(?,?,?)",
                  (str(ext_id), json.dumps(out), date.today().isoformat()))
        c.commit()
    return out
