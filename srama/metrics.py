"""Training load and performance-management chart (fitness / fatigue / form)."""
from __future__ import annotations

import math
from datetime import date, timedelta

RUN_LIKE = {"running", "trail_running", "hiking", "walking", "track_running", "treadmill_running", "run", "trail"}


def activity_load(a: dict, s: dict) -> float:
    """HR-based load (hrTSS-like): hours * ratio^2 * 100, plus an elevation bonus for run/hike."""
    hours = (a.get("duration_s") or 0) / 3600
    hr = a.get("avg_hr")
    if hr and s["lthr"] > s["rest_hr"]:
        ratio = max(0.0, (hr - s["rest_hr"]) / (s["lthr"] - s["rest_hr"]))
        load = hours * (ratio ** 2) * 100
    else:
        load = hours * s["default_load_per_hour"]
    sport = (a.get("sport") or "").lower()
    if sport in RUN_LIKE:
        load += (a.get("elev_gain_m") or 0) / 100 * s["elev_load_per_100m"]
    return round(load, 1)


def recompute_loads(c, s: dict) -> int:
    rows = c.execute("SELECT id, sport, duration_s, avg_hr, elev_gain_m FROM activities").fetchall()
    for r in rows:
        c.execute("UPDATE activities SET load=? WHERE id=?", (activity_load(dict(r), s), r["id"]))
    c.commit()
    return len(rows)


def pmc(c, s: dict, days: int = 180) -> list[dict]:
    """Daily CTL/ATL/TSB. Warm-up starts at the first activity so early values are not zero-biased."""
    first = c.execute("SELECT MIN(day) d FROM activities").fetchone()["d"]
    today = date.today()
    if not first:
        return []
    start = min(date.fromisoformat(first), today - timedelta(days=days))
    loads: dict[str, float] = {}
    for r in c.execute("SELECT day, SUM(load) l FROM activities GROUP BY day"):
        loads[r["day"]] = r["l"] or 0.0
    kc = math.exp(-1 / s["ctl_days"])
    ka = math.exp(-1 / s["atl_days"])
    ctl = atl = 0.0
    out = []
    d = start
    while d <= today:
        ds = d.isoformat()
        L = loads.get(ds, 0.0)
        tsb = ctl - atl  # form = yesterday's fitness - fatigue
        ctl = ctl * kc + L * (1 - kc)
        atl = atl * ka + L * (1 - ka)
        out.append({"date": ds, "load": round(L, 1), "ctl": round(ctl, 1), "atl": round(atl, 1), "tsb": round(tsb, 1)})
        d += timedelta(days=1)
    cut = (today - timedelta(days=days)).isoformat()
    cut = max(cut, first)  # no flat zero stretch before the first activity
    return [r for r in out if r["date"] >= cut]


def weekly_totals(c, weeks: int = 12) -> list[dict]:
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    start = monday - timedelta(weeks=weeks - 1)
    rows = c.execute(
        "SELECT day, distance_m, duration_s, elev_gain_m, load FROM activities WHERE day >= ?", (start.isoformat(),)
    ).fetchall()
    b: dict[str, dict] = {}
    for i in range(weeks):
        w = (start + timedelta(weeks=i)).isoformat()
        b[w] = {"week_start": w, "sessions": 0, "km": 0.0, "hours": 0.0, "elev_m": 0.0, "load": 0.0}
    for r in rows:
        d = date.fromisoformat(r["day"])
        w = (d - timedelta(days=d.weekday())).isoformat()
        if w in b:
            x = b[w]
            x["sessions"] += 1
            x["km"] += (r["distance_m"] or 0) / 1000
            x["hours"] += (r["duration_s"] or 0) / 3600
            x["elev_m"] += r["elev_gain_m"] or 0
            x["load"] += r["load"] or 0
    return [{**x, "km": round(x["km"], 1), "hours": round(x["hours"], 1), "elev_m": round(x["elev_m"]), "load": round(x["load"])} for x in b.values()]
