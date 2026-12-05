"""Riwayat latihan: rekor, tren per tahun, dan analisis kemampuan saat ini (aturan sederhana, bukan model prediksi)."""
from __future__ import annotations

import json
import math
from datetime import date, timedelta

from . import metrics, performance

RIDE_WORDS = ("cycl", "bik", "ride", "gravel")


def group(sport: str | None) -> str:
    s = (sport or "").lower()
    if "run" in s and "hik" not in s:
        return "run"
    if any(w in s for w in RIDE_WORDS):
        return "ride"
    if "hik" in s or "walk" in s:
        return "walk"
    return "other"


def _act(r) -> dict:
    return {"id": r["id"], "day": r["day"], "name": r["name"], "sport": r["sport"],
            "distance_m": r["distance_m"], "duration_s": r["duration_s"], "elev_gain_m": r["elev_gain_m"]}


def _all(c):
    return c.execute("SELECT id,day,start_time,name,sport,distance_m,duration_s,elev_gain_m,avg_hr,load FROM activities").fetchall()


def _garmin_prs(c) -> dict:
    r = c.execute("SELECT v FROM kv WHERE k='garmin_profile'").fetchone()
    try:
        return (json.loads(r["v"]).get("prs") or {}) if r else {}
    except Exception:  # noqa: BLE001
        return {}


# jendela jarak untuk "terbaik di aktivitas penuh" (km): tidak menormalkan, hanya aktivitas dengan jarak hampir pas
WINDOWS = {"5k": (4.95, 5.35, "5K"), "10k": (9.95, 10.6, "10K"), "half": (21.0, 21.9, "Half marathon"), "full": (42.0, 43.4, "Marathon")}
PR_TYPES = {"3": "5k", "4": "10k", "5": "half", "6": "full"}


def records(c) -> dict:
    rows = [r for r in _all(c)]
    runs = [r for r in rows if group(r["sport"]) == "run" and (r["distance_m"] or 0) > 0]
    rides = [r for r in rows if group(r["sport"]) == "ride" and (r["distance_m"] or 0) > 0]

    def best(lst, key, reverse=True):
        lst = [r for r in lst if r[key]]
        if not lst:
            return None
        return max(lst, key=lambda r: r[key]) if reverse else min(lst, key=lambda r: r[key])

    out = []

    def add(key, label, kind, r, value):
        if r is not None and value:
            out.append({"key": key, "label": label, "kind": kind, "value": value, "activity": _act(r)})

    r = best(runs, "distance_m"); add("longest_run", "Lari terjauh", "dist", r, r and r["distance_m"])
    r = best(runs, "duration_s"); add("longest_run_time", "Lari terlama", "time", r, r and r["duration_s"])
    r = best([x for x in runs], "elev_gain_m"); add("climb_run", "Tanjakan terbesar (lari)", "elev", r, r and r["elev_gain_m"])
    r = best(rides, "distance_m"); add("longest_ride", "Sepeda terjauh", "dist", r, r and r["distance_m"])
    r = best(rides, "duration_s"); add("longest_ride_time", "Sepeda terlama", "time", r, r and r["duration_s"])
    r = best(rides, "elev_gain_m"); add("climb_ride", "Tanjakan terbesar (sepeda)", "elev", r, r and r["elev_gain_m"])
    r = best(rows, "elev_gain_m"); add("climb_any", "Tanjakan terbesar (semua)", "elev", r, r and r["elev_gain_m"])
    r = best(rows, "duration_s"); add("longest_any", "Aktivitas terlama", "time", r, r and r["duration_s"])
    r = best(rows, "load"); add("max_load", "Load sesi tertinggi", "load", r, r and r["load"])

    prs = _garmin_prs(c)
    efforts = []
    for k, (lo, hi, label) in WINDOWS.items():
        cand = [r for r in runs if lo <= (r["distance_m"] or 0) / 1000 <= hi and r["duration_s"]]
        a = min(cand, key=lambda r: r["duration_s"]) if cand else None
        g = next((v for t, v in prs.items() if PR_TYPES.get(t) == k), None)
        efforts.append({"key": k, "label": label, "full_activity": ({**_act(a), "time_s": a["duration_s"]} if a else None),
                        "garmin_pr": g})
    return {"records": out, "efforts": efforts, "garmin_prs": prs}


def yearly(c) -> dict:
    ys: dict[str, dict] = {}
    ms: dict[str, dict] = {}
    for r in _all(c):
        y, m = r["day"][:4], r["day"][:7]
        g = group(r["sport"])
        for bucket, key in ((ys, y), (ms, m)):
            b = bucket.setdefault(key, {"period": key, "sessions": 0, "run_km": 0.0, "ride_km": 0.0, "hours": 0.0, "elev_m": 0.0, "load": 0.0, "run_n": 0, "ride_n": 0})
            b["sessions"] += 1
            b["hours"] += (r["duration_s"] or 0) / 3600
            b["elev_m"] += r["elev_gain_m"] or 0
            b["load"] += r["load"] or 0
            if g == "run":
                b["run_km"] += (r["distance_m"] or 0) / 1000; b["run_n"] += 1
            elif g == "ride":
                b["ride_km"] += (r["distance_m"] or 0) / 1000; b["ride_n"] += 1

    def fin(b):
        return {**b, "run_km": round(b["run_km"], 1), "ride_km": round(b["ride_km"], 1), "hours": round(b["hours"], 1),
                "elev_m": round(b["elev_m"]), "load": round(b["load"])}

    months = sorted(ms)[-24:]
    return {"years": [fin(ys[k]) for k in sorted(ys)], "months": [fin(ms[k]) for k in months]}


def status(c) -> dict:
    a = c.execute("SELECT COUNT(*) n, MIN(day) first, MAX(day) last, SUM(hr_hist IS NOT NULL AND hr_hist!='') hh, "
                  "SUM(avg_hr IS NOT NULL) hr, SUM(elev_gain_m IS NOT NULL) el FROM activities").fetchone()
    src = {r["source"]: r["n"] for r in c.execute("SELECT source, COUNT(*) n FROM activities GROUP BY source")}
    w = c.execute("SELECT COUNT(*) n, MIN(day) first, MAX(day) last FROM wellness").fetchone()
    det = c.execute("SELECT COUNT(*) n FROM activity_detail").fetchone()["n"]
    k = c.execute("SELECT v FROM kv WHERE k='wellness_done_to'").fetchone()
    return {"activities": dict(a), "sources": src, "wellness": dict(w), "details_cached": det,
            "wellness_backfill_to": k["v"] if k else None}


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def analysis(c, s: dict, today: date | None = None) -> dict:
    today = today or date.today()
    monday = today - timedelta(days=today.weekday())
    rows = _all(c)
    runs = [r for r in rows if group(r["sport"]) == "run"]

    def wk_sum(lst, w0, w1, field, scale=1.0):
        a, b = (monday - timedelta(weeks=w0)).isoformat(), (monday - timedelta(weeks=w1)).isoformat()
        return sum((r[field] or 0) for r in lst if b <= r["day"] < a) / scale

    items = []
    notes = []

    # volume lari (minggu berjalan tidak dihitung; 8 minggu penuh terakhir vs 8 sebelumnya)
    v8 = wk_sum(runs, 0, 8, "distance_m", 1000) / 8
    v4 = wk_sum(runs, 0, 4, "distance_m", 1000) / 4
    vp = wk_sum(runs, 8, 16, "distance_m", 1000) / 8
    items.append({"label": "Volume lari", "value": f"{v8:.1f} km/minggu (8 minggu), {v4:.1f} (4 minggu terakhir)",
                  "note": (f"8 minggu sebelumnya {vp:.1f} km/minggu" if vp else "belum ada pembanding")})
    if vp and v8 < vp * 0.7:
        notes.append(f"Volume lari 8 minggu terakhir turun {round((1 - v8 / vp) * 100)}% dibanding 8 minggu sebelumnya.")
    elif vp and v8 > vp * 1.3:
        notes.append(f"Volume lari 8 minggu terakhir naik {round((v8 / vp - 1) * 100)}% dibanding 8 minggu sebelumnya.")

    # konsistensi
    cut8 = (monday - timedelta(weeks=8)).isoformat()
    sess8 = [r for r in rows if cut8 <= r["day"] < monday.isoformat()]
    empty_weeks = sum(1 for i in range(1, 9) if not any(
        (monday - timedelta(weeks=i)).isoformat() <= r["day"] < (monday - timedelta(weeks=i - 1)).isoformat() for r in sess8))
    items.append({"label": "Konsistensi", "value": f"{len(sess8) / 8:.1f} sesi/minggu", "note": f"{empty_weeks} dari 8 minggu tanpa aktivitas"})

    # jarak terjauh
    def longest(lst, since_day):
        l = [r["distance_m"] or 0 for r in lst if r["day"] >= since_day]
        return max(l) / 1000 if l else 0
    l8 = longest(runs, cut8)
    l12 = longest(runs, (today - timedelta(days=365)).isoformat())
    lall = longest(runs, "0000")
    items.append({"label": "Lari terjauh", "value": f"{l8:.1f} km (8 minggu), {l12:.1f} km (12 bulan)", "note": f"sepanjang waktu {lall:.1f} km"})

    # tanjakan
    e8 = wk_sum(rows, 0, 8, "elev_gain_m") / 8
    emax = max([r["elev_gain_m"] or 0 for r in rows if r["day"] >= (today - timedelta(days=365)).isoformat()] or [0])
    items.append({"label": "Tanjakan", "value": f"{e8:.0f} m/minggu (semua aktivitas, 8 minggu)", "note": f"sesi terbesar 12 bulan: {emax:.0f} m"})

    # kebugaran (CTL)
    pm = metrics.pmc(c, s, 400)
    if pm:
        now = pm[-1]
        peak = max(pm[-365:], key=lambda r: r["ctl"])
        ago = pm[-91]["ctl"] if len(pm) > 91 else None
        pct = round(now["ctl"] / peak["ctl"] * 100) if peak["ctl"] else None
        items.append({"label": "Kebugaran (CTL)", "value": f"{now['ctl']} sekarang, puncak 12 bulan {peak['ctl']} ({peak['date']})",
                      "note": (f"{pct}% dari puncak" if pct is not None else "") + (f"; 90 hari lalu {ago}" if ago is not None else "")})
        if pct is not None and pct < 50:
            notes.append(f"Kebugaran (CTL) sekitar {pct}% dari puncaknya ({peak['date']}), sehingga tubuh sedang jauh di bawah level terbaik.")
        elif pct is not None and pct >= 90:
            notes.append("Kebugaran (CTL) mendekati puncak 12 bulan.")
        items.append({"label": "Kesegaran (TSB)", "value": str(now["tsb"]), "note": "positif = lebih segar daripada lelah"})

    # intensitas
    z = performance.weekly_zones(c, s, 8)
    if z["total_pct"] and sum(z["total_pct"]):
        items.append({"label": "Distribusi intensitas (8 minggu)", "value": f"mudah {z['low_pct']}%, Z3 {z['mid_pct']}%, keras {z['high_pct']}%", "note": z["hint"]})

    # kapasitas lomba
    f = performance.estimate_vdot(c, s)
    prof = c.execute("SELECT v FROM kv WHERE k='garmin_profile'").fetchone()
    g = json.loads(prof["v"]) if prof else {}
    cap = []
    if f.get("vdot"):
        cap.append(f"VDOT SRAMA {f['vdot']}")
    if g.get("vo2max"):
        cap.append(f"VO2max Garmin {g['vo2max']}")
    if g.get("pred_10k"):
        cap.append(f"prediksi Garmin 10K {int(g['pred_10k'] // 60)}:{int(g['pred_10k'] % 60):02d}")
    items.append({"label": "Kapasitas lomba", "value": "; ".join(cap) or "belum ada estimasi", "note": "prediksi jam tangan hanya perkiraan; hasil lomba nyata lebih akurat"})

    # pemulihan harian
    w = c.execute("SELECT day,hrv,rhr FROM wellness WHERE day>=? ORDER BY day", ((today - timedelta(days=30)).isoformat(),)).fetchall()
    h7 = _avg([r["hrv"] for r in w if r["day"] >= (today - timedelta(days=7)).isoformat()]); h30 = _avg([r["hrv"] for r in w])
    r7 = _avg([r["rhr"] for r in w if r["day"] >= (today - timedelta(days=7)).isoformat()]); r30 = _avg([r["rhr"] for r in w])
    if h7 and h30:
        items.append({"label": "HRV / RHR (7 hari vs 30 hari)", "value": f"HRV {h7:.0f} vs {h30:.0f} ms; RHR {r7:.0f} vs {r30:.0f} bpm" if r7 and r30 else f"HRV {h7:.0f} vs {h30:.0f} ms",
                      "note": "tren, bukan diagnosis"})
    return {"items": items, "summary": notes}


def classify(z12: float, z34: float, z5: float) -> tuple[str, float | None]:
    """Klasifikasi distribusi 3 zona (Z1+2 / Z3+4 / Z5+) dengan Polarization Index (Treff dkk. 2019):
    PI = log10(Z1/Z2 x Z3) dalam persen. Aturan kategori berupa pendekatan, bukan definisi baku."""
    pi = math.log10(z12 / z34 * z5) if z12 > 0 and z34 > 0 and z5 > 0 else None
    a, b, c = z12 / 100, z34 / 100, z5 / 100
    if a >= 0.9 and c < 0.05:
        return "Base", pi
    if a >= 0.75 and c > b:
        return "Polarized", pi
    if a > b > c:
        return "Pyramidal", pi
    if c >= 0.2:
        return "HIIT", pi
    if b >= a:
        return "Threshold", pi
    return "Unik", pi


def totals(c, s: dict, start: str, end: str) -> dict:
    rows = c.execute("SELECT day,sport,distance_m,duration_s,elev_gain_m,load,calories,avg_hr,hr_hist FROM activities "
                     "WHERE day>=? AND day<=? ORDER BY day", (start, end)).fetchall()
    groups: dict[str, dict] = {}
    wk, days = set(), set()
    tot = {"n": 0, "dist_m": 0.0, "dur_s": 0.0, "elev_m": 0.0, "load": 0.0, "kcal": 0.0}
    z = [0.0] * 7
    no_hr = 0
    for r in rows:
        g = group(r["sport"])
        b = groups.setdefault(g, {"group": g, "n": 0, "dist_m": 0.0, "dur_s": 0.0, "elev_m": 0.0, "load": 0.0})
        for tgt in (b, tot):
            tgt["n"] += 1
            tgt["dist_m"] += r["distance_m"] or 0
            tgt["dur_s"] += r["duration_s"] or 0
            tgt["elev_m"] += r["elev_gain_m"] or 0
            tgt["load"] += r["load"] or 0
        tot["kcal"] += r["calories"] or 0
        d = date.fromisoformat(r["day"])
        days.add(r["day"])
        wk.add((d - timedelta(days=d.weekday())).isoformat())
        if r["avg_hr"]:
            zz, _ = performance.activity_zones(r["hr_hist"], r["avg_hr"], r["duration_s"], s["lthr"], performance.ZONE7_FRACS)
            z = [a + b_ for a, b_ in zip(z, zz)]
        else:
            no_hr += 1
    span = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    zt = sum(z)
    pct = [round(x / zt * 100, 1) if zt else 0 for x in z]
    z12, z34, z5 = pct[0] + pct[1], pct[2] + pct[3], sum(pct[4:])
    cls, pi = classify(z12, z34, z5) if zt else (None, None)
    for b in groups.values():
        for k in ("dist_m", "dur_s", "elev_m", "load"):
            b[k] = round(b[k])
    return {"start": start, "end": end, "activities": tot["n"], "weeks_active": len(wk), "span_days": span, "days_active": len(days),
            "dist_m": round(tot["dist_m"]), "dur_s": round(tot["dur_s"]), "elev_m": round(tot["elev_m"]), "load": round(tot["load"]),
            "kcal": round(tot["kcal"]), "groups": list(groups.values()),
            "zones": {"names": performance.ZONE7_NAMES, "seconds": [round(x) for x in z], "pct": pct,
                      "bounds": [round(s["lthr"] * f) for f in performance.ZONE7_FRACS],
                      "three": {"z12": round(z12, 1), "z34": round(z34, 1), "z5": round(z5, 1)}, "class": cls,
                      "pi": round(pi, 2) if pi is not None else None, "no_hr": no_hr}}


def _hav(a_lat, a_lon, b_lat, b_lon) -> float:
    r = math.pi / 180
    dp, dl = (b_lat - a_lat) * r, (b_lon - a_lon) * r
    h = math.sin(dp / 2) ** 2 + math.cos(a_lat * r) * math.cos(b_lat * r) * math.sin(dl / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def similar_routes(c, min_n: int = 2, start_tol_km: float = 0.4, end_tol_km: float = 0.8, dist_tol: float = 0.10) -> dict:
    """Kelompokkan aktivitas yang kemungkinan rute sama: olahraga sama, titik awal dan akhir berdekatan, jarak mirip (+-10%).
    Pendekatan heuristik dari koordinat awal/akhir; bukan pencocokan jalur penuh."""
    rows = c.execute("SELECT id,day,start_time,name,sport,distance_m,duration_s,elev_gain_m,avg_hr,start_lat,start_lon,end_lat,end_lon "
                     "FROM activities WHERE start_lat IS NOT NULL AND start_lon IS NOT NULL AND distance_m>1000 ORDER BY start_time").fetchall()
    total_with = len(rows)
    missing = c.execute("SELECT COUNT(*) n FROM activities WHERE start_lat IS NULL AND distance_m>1000").fetchone()["n"]
    clusters: list[dict] = []
    for r in rows:
        g = group(r["sport"])
        if g == "other":
            continue
        el, eo = r["end_lat"], r["end_lon"]
        for cl in clusters:
            if cl["group"] != g:
                continue
            if _hav(cl["lat"], cl["lon"], r["start_lat"], r["start_lon"]) > start_tol_km:
                continue
            if abs(r["distance_m"] - cl["dist"]) / cl["dist"] > dist_tol:
                continue
            if el is not None and cl["elat"] is not None and _hav(cl["elat"], cl["elon"], el, eo) > end_tol_km:
                continue
            cl["acts"].append(r)
            break
        else:
            clusters.append({"group": g, "lat": r["start_lat"], "lon": r["start_lon"], "elat": el, "elon": eo,
                             "dist": r["distance_m"], "acts": [r]})
    out = []
    for cl in clusters:
        a = cl["acts"]
        if len(a) < min_n:
            continue
        names = {}
        for x in a:
            if x["name"]:
                names[x["name"]] = names.get(x["name"], 0) + 1
        name = max(names, key=names.get) if names else "Rute tanpa nama"
        items = [{"id": x["id"], "day": x["day"], "time_s": x["duration_s"], "dist_m": x["distance_m"], "hr": x["avg_hr"],
                  "gain": x["elev_gain_m"], "speed_kmh": round(x["distance_m"] / x["duration_s"] * 3.6, 2) if x["duration_s"] else None}
                 for x in a]
        best = min((x for x in items if x["time_s"]), key=lambda x: x["time_s"], default=None)
        out.append({"id": a[0]["id"], "name": name, "group": cl["group"], "n": len(a), "km": round(sum(x["distance_m"] for x in a) / len(a) / 1000, 1),
                    "first": a[0]["day"], "last": a[-1]["day"], "lat": cl["lat"], "lon": cl["lon"], "best": best, "acts": items})
    out.sort(key=lambda x: (-x["n"], x["name"]))
    return {"clusters": out[:60], "with_coords": total_with, "missing_coords": missing}
