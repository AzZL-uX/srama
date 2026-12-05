"""Metrik performa yang terinspirasi COROS EvoLab, dihitung dari data apa pun (Garmin, FIT, file).

Semua angka di sini ESTIMASI dari ringkasan aktivitas dan detak jantung, bukan pengukuran lab.
- Kebugaran lari: estimasi VDOT/VO2max dari pace + HR, prediksi lomba rumus Daniels-Gilbert.
- Distribusi zona HR: waktu per zona berbasis LTHR (histogram HR bila ada, kalau tidak HR rata-rata).
- Pemulihan: antrean beban sesi. Rasio beban dan ramp rate: dari CTL/ATL.
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta

RUN_SPORTS = {"running", "trail_running", "track_running", "treadmill_running", "run", "trail"}
GAIN_FLAT_M = 6.0  # 1 m naik dianggap setara ~6 m datar (pendekatan kasar untuk trail)

TARGETS = [("5K", 5000.0), ("10K", 10000.0), ("Half", 21097.5), ("Maraton", 42195.0)]


# ---------- VDOT (Daniels-Gilbert) ----------
def vo2_at_speed(v_m_min: float) -> float:
    return -4.60 + 0.182258 * v_m_min + 0.000104 * v_m_min ** 2


def pct_max(t_min: float) -> float:
    return 0.8 + 0.1894393 * math.exp(-0.012778 * t_min) + 0.2989558 * math.exp(-0.1932605 * t_min)


def vdot_from_race(distance_m: float, time_s: float) -> float:
    t = time_s / 60
    return vo2_at_speed(distance_m / t) / pct_max(t)


def race_time_s(vdot: float, distance_m: float) -> float:
    lo, hi = 1.0, 2000.0  # menit
    for _ in range(80):
        mid = (lo + hi) / 2
        if vdot_from_race(distance_m, mid * 60) > vdot:
            lo = mid  # terlalu cepat untuk vdot ini -> butuh waktu lebih lama
        else:
            hi = mid
    return (lo + hi) / 2 * 60


def predictions(vdot: float) -> list[dict]:
    out = []
    for label, d in TARGETS:
        t = race_time_s(vdot, d)
        out.append({"label": label, "distance_km": round(d / 1000, 3), "time_s": round(t), "pace_s_per_km": round(t / (d / 1000))})
    return out


def _pctl(vals: list[float], q: float) -> float:
    v = sorted(vals)
    k = (len(v) - 1) * q
    f, c = math.floor(k), math.ceil(k)
    return v[f] if f == c else v[f] + (v[c] - v[f]) * (k - f)


def estimate_vdot(c, s: dict, today: date | None = None, days: int = 42) -> dict:
    """Estimasi VDOT dari lari ber-HR: %HRR ~ %VO2R (Swain). Ambil persentil 75 dari lari yang memenuhi syarat."""
    today = today or date.today()
    if s.get("vo2max_manual"):
        v = float(s["vo2max_manual"])
        return {"vdot": round(v, 1), "source": "manual", "n_runs": 0, "predictions": predictions(v)}
    rest, mx = s["rest_hr"], s["max_hr"]
    cut = (today - timedelta(days=days)).isoformat()
    est = []
    for r in c.execute("SELECT sport,distance_m,duration_s,elev_gain_m,avg_hr FROM activities WHERE day>=?", (cut,)):
        if (r["sport"] or "").lower() not in RUN_SPORTS or not r["avg_hr"] or not r["distance_m"] or not r["duration_s"]:
            continue
        mins = r["duration_s"] / 60
        if not 20 <= mins <= 100 or mx <= rest:
            continue
        f = (r["avg_hr"] - rest) / (mx - rest)
        if not 0.70 <= f <= 1.0:
            continue
        v = (r["distance_m"] + GAIN_FLAT_M * (r["elev_gain_m"] or 0)) / mins
        est.append(3.5 + (vo2_at_speed(v) - 3.5) / f)
    if len(est) < 2:
        return {"vdot": None, "source": "auto", "n_runs": len(est), "predictions": [],
                "note": "Butuh minimal 2 lari 20-100 menit dengan HR (intensitas sedang sampai keras) dalam 6 minggu terakhir."}
    v = round(_pctl(est, 0.75), 1)
    return {"vdot": v, "source": "auto", "n_runs": len(est), "predictions": predictions(v)}


def vdot_from_result(distance_km: float, time_s: float) -> dict:
    if distance_km <= 0 or time_s <= 0:
        raise ValueError("Jarak dan waktu harus lebih dari 0")
    if not 800 <= distance_km * 1000 <= 50000 or not 180 <= time_s <= 86400:
        raise ValueError("Pakai hasil lomba datar 0,8-50 km dengan waktu masuk akal")
    v = round(vdot_from_race(distance_km * 1000, time_s), 1)
    return {"vdot": v, "source": "lomba", "predictions": predictions(v)}


# ---------- Zona HR ----------
ZONE_FRACS = [0.81, 0.89, 0.93, 1.00]  # batas atas Z1..Z4 sebagai fraksi LTHR; Z5 di atasnya
ZONE_NAMES = ["Z1 Pemulihan", "Z2 Aerobik", "Z3 Tempo", "Z4 Ambang", "Z5 VO2max"]


def zone_bounds(lthr: float) -> list[int]:
    return [round(lthr * f) for f in ZONE_FRACS]


ZONE7_FRACS = [0.81, 0.89, 0.93, 1.00, 1.03, 1.06]  # 7 zona (Z5a/b/c dipisah); pendekatan, batas ditampilkan di UI
ZONE7_NAMES = ["Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Z7"]


def zone_of(hr: float, bounds: list[int]) -> int:
    for i, b in enumerate(bounds):
        if hr < b:
            return i
    return len(bounds)


def activity_zones(hist_json: str | None, avg_hr: float | None, duration_s: float | None, lthr: float,
                   fracs: list[float] | None = None) -> tuple[list[float], bool]:
    """(detik per zona, estimasi?)  estimasi=True bila hanya dari HR rata-rata. Default 5 zona; fracs untuk model lain."""
    fr = fracs or ZONE_FRACS
    b = [round(lthr * f) for f in fr]
    z = [0.0] * (len(fr) + 1)
    if hist_json:
        try:
            h = json.loads(hist_json)
        except ValueError:
            h = {}
        for bpm, sec in h.items():
            z[zone_of(float(bpm), b)] += float(sec)
        if sum(z) > 0:
            return z, False
    if avg_hr and duration_s:
        z[zone_of(avg_hr, b)] += duration_s
        return z, True
    return z, True


def weekly_zones(c, s: dict, weeks: int = 8, today: date | None = None) -> dict:
    today = today or date.today()
    monday = today - timedelta(days=today.weekday())
    start = monday - timedelta(weeks=weeks - 1)
    wk = {(start + timedelta(weeks=i)).isoformat(): [0.0] * 5 for i in range(weeks)}
    est_s = tot_s = 0.0
    for r in c.execute("SELECT day,duration_s,avg_hr,hr_hist FROM activities WHERE day>=? AND avg_hr IS NOT NULL", (start.isoformat(),)):
        z, est = activity_zones(r["hr_hist"], r["avg_hr"], r["duration_s"], s["lthr"])
        d = date.fromisoformat(r["day"])
        key = (d - timedelta(days=d.weekday())).isoformat()
        if key in wk:
            for i in range(5):
                wk[key][i] += z[i]
            tot_s += sum(z)
            est_s += sum(z) if est else 0
    total = [sum(v[i] for v in wk.values()) for i in range(5)]
    allsec = sum(total)
    pct = [round(x / allsec * 100, 1) if allsec else 0 for x in total]
    low, mid, high = pct[0] + pct[1], pct[2], pct[3] + pct[4]
    if not allsec:
        hint = "Belum ada data HR."
    elif high > 25:
        hint = "Intensitas tinggi (Z4-Z5) cukup besar; pastikan ada hari mudah yang benar-benar mudah."
    elif mid >= 30:
        hint = "Banyak waktu di Z3 (zona abu-abu): terlalu keras untuk mudah, terlalu santai untuk keras."
    elif low >= 75:
        hint = "Distribusi mendekati pola 80/20: mayoritas mudah, sebagian kecil keras."
    else:
        hint = "Campuran; targetkan sekitar 80% waktu di Z1-Z2 untuk basis aerobik."
    return {
        "bounds": zone_bounds(s["lthr"]), "names": ZONE_NAMES,
        "weeks": [{"week_start": k, "minutes": [round(x / 60) for x in v]} for k, v in wk.items()],
        "total_pct": pct, "low_pct": round(low, 1), "mid_pct": round(mid, 1), "high_pct": round(high, 1),
        "estimated_share_pct": round(est_s / tot_s * 100) if tot_s else 0, "hint": hint,
    }


# ---------- Pemulihan, rasio beban, ramp rate ----------
def recovery(c, now: datetime | None = None) -> dict:
    """Antrean beban: tiap sesi menambah waktu pemulihan (0,4 jam per poin load, maks 72 jam),
    sisa sebelumnya berkurang seiring waktu. Total dibatasi 96 jam."""
    now = now or datetime.now()
    since = (now - timedelta(days=10)).strftime("%Y-%m-%d")
    rem, prev_end, last = 0.0, None, None
    rows = c.execute("SELECT start_time,duration_s,load,name FROM activities WHERE day>=? AND load>=10 ORDER BY start_time", (since,)).fetchall()
    for r in rows:
        try:
            end = datetime.strptime(r["start_time"][:19], "%Y-%m-%d %H:%M:%S") + timedelta(seconds=r["duration_s"] or 0)
        except ValueError:
            continue
        if prev_end is not None:
            rem = max(0.0, rem - (end - prev_end).total_seconds() / 3600)
        rem = min(96.0, rem + min(72.0, 0.4 * (r["load"] or 0)))
        prev_end, last = end, r
    if prev_end is None:
        return {"hours_left": 0, "ready_at": None, "last_session": None}
    left = max(0.0, rem - (now - prev_end).total_seconds() / 3600)
    return {
        "hours_left": round(left), "ready_at": (now + timedelta(hours=left)).strftime("%Y-%m-%d %H:%M") if left else None,
        "last_session": {"name": last["name"], "start": last["start_time"], "load": round(last["load"] or 0)},
    }


def load_status(pm: list[dict]) -> dict:
    if not pm:
        return {}
    cur = pm[-1]
    week_ago = next((r for r in reversed(pm[:-1]) if r["date"] <= (date.fromisoformat(cur["date"]) - timedelta(days=7)).isoformat()), None)
    ratio = round(cur["atl"] / cur["ctl"], 2) if cur["ctl"] > 1 else None
    if ratio is None:
        rl = "Belum cukup data"
    elif ratio < 0.8:
        rl = "Rendah: beban terbaru di bawah kebiasaan (fitness bisa turun)"
    elif ratio <= 1.3:
        rl = "Optimal: beban sejalan dengan fitness"
    elif ratio <= 1.5:
        rl = "Tinggi: kelelahan menumpuk, pantau pemulihan"
    else:
        rl = "Overreaching: naik terlalu cepat, kurangi beban"
    ramp = round(cur["ctl"] - week_ago["ctl"], 1) if week_ago else None
    if ramp is None:
        pl = "Belum cukup data"
    elif ramp > 8:
        pl = "Terlalu cepat (>8/minggu): risiko cedera naik"
    elif ramp >= 5:
        pl = "Agresif (5-8/minggu): hanya untuk blok singkat"
    elif ramp >= 0:
        pl = "Wajar: kenaikan bertahap"
    else:
        pl = "Turun: fitness menurun minggu ini"
    return {"ctl": cur["ctl"], "atl": cur["atl"], "tsb": cur["tsb"], "ratio": ratio, "ratio_label": rl,
            "ramp_per_week": ramp, "ramp_label": pl}
