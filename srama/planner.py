"""Template-based periodised plan generator (base -> build -> peak -> taper).

This is a rule-of-thumb generator, not a coaching algorithm: it spreads a weekly load target over
easy / quality / long / strength sessions and lets you edit every workout afterwards.
"""
from __future__ import annotations

from datetime import date, timedelta

# load per hour by session kind (matches metrics.activity_load scale, roughly)
RATE = {"easy": 45, "long": 55, "quality": 80, "strength": 45}
def LONG_CAP(distance_km: float) -> int:
    """Longest single session (minutes) worth prescribing for a race of this length."""
    if distance_km <= 10:
        return 80
    if distance_km <= 21.1:
        return 110
    if distance_km <= 42.2:
        return 180
    if distance_km <= 70:
        return 270
    return 330


DAY_IDX = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def _steps(kind: str, phase: str, week: int) -> list[dict]:
    if kind == "quality":
        if phase == "base":
            return [{"kind": "warmup", "min": 15, "target": "mudah"},
                    {"kind": "work", "reps": 6, "min": 1, "target": "strides cepat"},
                    {"kind": "rest", "reps": 6, "min": 1.5, "target": "jalan/jog"},
                    {"kind": "cooldown", "min": 10, "target": "mudah"}]
        if phase == "build":
            reps = 4 + min(week // 2, 4)
            return [{"kind": "warmup", "min": 15, "target": "mudah"},
                    {"kind": "work", "reps": reps, "min": 4, "target": "tanjakan, usaha ~ threshold"},
                    {"kind": "rest", "reps": reps, "min": 3, "target": "turun jog"},
                    {"kind": "cooldown", "min": 10, "target": "mudah"}]
        if phase == "peak":
            return [{"kind": "warmup", "min": 15, "target": "mudah"},
                    {"kind": "work", "reps": 3, "min": 12, "target": "tempo / pace lomba"},
                    {"kind": "rest", "reps": 3, "min": 4, "target": "jog ringan"},
                    {"kind": "cooldown", "min": 10, "target": "mudah"}]
        return [{"kind": "warmup", "min": 15, "target": "mudah"},
                {"kind": "work", "reps": 4, "min": 2, "target": "ritme lomba"},
                {"kind": "rest", "reps": 4, "min": 2, "target": "jog"},
                {"kind": "cooldown", "min": 10, "target": "mudah"}]
    return []


def generate(race_name: str, race_date: str, distance_km: float, elev_gain_m: float,
             days_per_week: int, long_day: str, current_ctl: float, start: str | None = None,
             strength_days: int = 1, recovery_every: int = 4, recovery_drop: float = 0.25) -> dict:
    race = date.fromisoformat(race_date)
    today = date.fromisoformat(start) if start else date.today()
    start_monday = today - timedelta(days=today.weekday())
    race_monday = race - timedelta(days=race.weekday())
    n_weeks = max(1, (race_monday - start_monday).days // 7 + 1)

    long_km_race = distance_km >= 40
    taper_w = 2 if distance_km >= 30 else 1
    peak_w = 3 if n_weeks >= 8 else (2 if n_weeks >= 5 else 0)
    base_w = max(0, (n_weeks - taper_w - peak_w) // 3)
    base_weekly = max(current_ctl * 7, 100.0)          # start where you are
    ceiling = base_weekly * (2.0 if long_km_race else 1.6)  # peak week ceiling relative to start

    weeks = []
    for w in range(n_weeks):
        remaining = n_weeks - 1 - w
        if remaining < taper_w:
            phase = "taper"
        elif remaining < taper_w + peak_w:
            phase = "peak"
        elif w < base_w:
            phase = "base"
        else:
            phase = "build"
        weeks.append({"idx": w, "monday": start_monday + timedelta(weeks=w), "phase": phase})

    # target load per week
    ramp_weeks = [x for x in weeks if x["phase"] in ("base", "build", "peak")]
    n_ramp = max(1, len(ramp_weeks))
    for k, wk in enumerate(ramp_weeks):
        frac = (k + 1) / n_ramp
        t = base_weekly + (ceiling - base_weekly) * frac
        wk["recovery"] = False
        if recovery_every >= 2 and (k + 1) % recovery_every == 0 and wk["phase"] != "peak":   # minggu pemulihan
            t *= 1 - recovery_drop
            wk["recovery"] = True
        wk["target"] = round(t)
    peak_t = max([x["target"] for x in ramp_weeks] or [base_weekly])
    t_idx = 0
    for wk in weeks:
        if wk["phase"] == "taper":
            wk["target"] = round(peak_t * (0.6 if t_idx == 0 and taper_w > 1 else 0.4 if taper_w > 1 else 0.5))
            t_idx += 1

    # session layout
    ld = DAY_IDX.get(long_day.lower()[:3], 5)
    days_per_week = max(3, min(6, int(days_per_week)))
    pool = [d for d in range(7) if d != ld]
    pref = [1, 3, 2, 4, 0, 5, 6]                           # tue, thu, wed, fri, mon ...
    run_days = [d for d in pref if d in pool][: days_per_week - 1]
    qd = 1 if 1 in run_days else run_days[0]
    str_days = [d for d in [0, 4, 2] if d not in run_days + [ld]][:strength_days] or \
               [d for d in [0, 4, 2] if d != ld][:strength_days]
    easy_days = [d for d in run_days if d != qd]

    sessions = []
    for wk in weeks:
        T = wk["target"]
        ph = wk["phase"]
        share = {"long": 0.34, "quality": 0.20 if ph != "taper" else 0.15, "strength": 0.08 if ph != "taper" else 0.04}
        share["easy_total"] = 1 - sum(share.values())
        plan_week = []
        plan_week.append((ld, "long", f"Long run ({ph})", T * share["long"]))
        plan_week.append((qd, "quality", {"base": "Strides", "build": "Tanjakan interval", "peak": "Tempo / ritme lomba", "taper": "Ritme lomba pendek"}[ph], T * share["quality"]))
        for d in easy_days:
            plan_week.append((d, "easy", "Easy run", T * share["easy_total"] / max(1, len(easy_days))))
        for d in str_days:
            plan_week.append((d, "strength", "Strength", T * share["strength"] / max(1, len(str_days))))
        for d, kind, title, load in plan_week:
            day = wk["monday"] + timedelta(days=d)
            if day < today or day > race:
                continue
            minutes = round(load / RATE[kind] * 60 / 5) * 5
            if kind == "long":
                minutes = min(minutes, LONG_CAP(distance_km))   # keep long runs sensible for the race distance
            if minutes < 20:
                minutes = 20
            sport = "strength_training" if kind == "strength" else ("trail_running" if elev_gain_m / max(distance_km, 1) > 25 else "running")
            steps = _steps(kind, ph, wk["idx"])
            step_total = sum(st.get("min", 0) * st.get("reps", 1) for st in steps)
            minutes = max(minutes, round(step_total))     # a structured workout is at least as long as its steps
            sessions.append({
                "day": day.isoformat(), "title": title, "sport": sport, "kind": kind,
                "duration_min": minutes, "target_load": round(load),
                "steps": steps, "notes": f"Fase {ph}, minggu {wk['idx'] + 1}/{n_weeks}",
                "phase": ph,
            })
    sessions.append({
        "day": race.isoformat(), "title": f"RACE: {race_name}", "sport": "running", "kind": "race",
        "duration_min": 0, "target_load": 0, "steps": [], "notes": f"{distance_km:g} km, +{elev_gain_m:g} m", "phase": "race",
    })
    summary = [{"week_start": w["monday"].isoformat(), "phase": w["phase"], "target_load": w["target"], "recovery": bool(w.get("recovery"))} for w in weeks]
    return {"weeks": summary, "sessions": sorted(sessions, key=lambda s: s["day"])}
