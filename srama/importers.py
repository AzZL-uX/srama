"""File importers: FIT (activities, e.g. exported from Coros/Garmin/any watch) and GPX (courses)."""
from __future__ import annotations

import io
import json
import math
from defusedxml import ElementTree as ET
from datetime import datetime


def parse_fit(data: bytes) -> dict | None:
    """Return one activity summary from a FIT file's session message."""
    from fitparse import FitFile

    ff = FitFile(io.BytesIO(data))
    sess = None
    hist: dict[int, float] = {}
    prev_ts = None
    for m in ff.get_messages():
        if m.name == "session" and sess is None:
            sess = {f.name: f.value for f in m}
        elif m.name == "record":
            ts, hr = m.get_value("timestamp"), m.get_value("heart_rate")
            if ts is not None and hr:
                if prev_ts is not None:
                    dt = (ts - prev_ts).total_seconds()
                    if 0 < dt <= 10:  # lewati jeda/pause panjang
                        hist[int(hr)] = hist.get(int(hr), 0.0) + dt
                prev_ts = ts
            else:
                prev_ts = ts if ts is not None else prev_ts
    if not sess or not sess.get("start_time"):
        return None
    st: datetime = sess["start_time"]
    sport = str(sess.get("sport") or "").lower()
    sub = str(sess.get("sub_sport") or "").lower()
    if sport == "running" and sub == "trail":
        sport = "trail_running"
    elif sport == "training" and sub in ("strength_training", "hiit", "cardio_training"):
        sport = "strength_training" if sub == "strength_training" else "hiit"
    return {
        "start_time": st.strftime("%Y-%m-%d %H:%M:%S"),
        "sport": sport or "other",
        "name": f"{sport or 'activity'} {st:%d %b}",
        "distance_m": float(sess.get("total_distance") or 0),
        "duration_s": float(sess.get("total_timer_time") or sess.get("total_elapsed_time") or 0),
        "elev_gain_m": float(sess.get("total_ascent") or 0),
        "avg_hr": sess.get("avg_heart_rate"),
        "max_hr": sess.get("max_heart_rate"),
        "calories": sess.get("total_calories"),
        "ext_id": f"{st:%Y%m%dT%H%M%S}-{int(sess.get('total_timer_time') or 0)}",
        "hr_hist": json.dumps({str(k): round(v) for k, v in hist.items()}) if hist else None,
    }


def _hav(a, b) -> float:
    R = 6371000.0
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def parse_gpx(data: bytes, name: str = "Rute") -> dict:
    root = ET.fromstring(data)
    pts = []
    for el in root.iter():
        if el.tag.split("}")[-1] in ("trkpt", "rtept"):
            lat, lon = float(el.attrib["lat"]), float(el.attrib["lon"])
            ele = 0.0
            for ch in el:
                if ch.tag.split("}")[-1] == "ele" and ch.text:
                    ele = float(ch.text)
            pts.append([lat, lon, ele])
    if len(pts) < 2:
        raise ValueError("GPX tidak berisi titik rute")
    for el in root.iter():
        if el.tag.split("}")[-1] == "name" and el.text and name == "Rute":
            name = el.text.strip()
            break
    dist = gain = loss = 0.0
    ref = pts[0][2]
    for i in range(1, len(pts)):
        dist += _hav(pts[i - 1], pts[i])
        diff = pts[i][2] - ref           # 3 m hysteresis filters GPS noise
        if diff > 3:
            gain += diff
            ref = pts[i][2]
        elif diff < -3:
            loss -= diff
            ref = pts[i][2]
    step = max(1, len(pts) // 1500)      # thin for the browser
    thin = pts[::step]
    if thin[-1] != pts[-1]:
        thin.append(pts[-1])
    return {"name": name, "distance_km": round(dist / 1000, 2), "gain_m": round(gain), "loss_m": round(loss),
            "points": json.dumps([[round(a, 5), round(b, 5), round(c, 1)] for a, b, c in thin])}
