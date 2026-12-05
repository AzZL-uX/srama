"""SRAMA API + static web UI. Run: srama  (http://127.0.0.1:8765)"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timedelta

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import auth, garmin_sync, history, importers, metrics, performance, planner
from .db import ACT_COLS, get_db, get_settings, save_settings

HERE = os.path.dirname(__file__)
app = FastAPI(title="SRAMA", docs_url=None, redoc_url=None, openapi_url=None)
app.middleware("http")(auth.middleware)
app.add_api_route("/login", auth.login_handler, methods=["GET", "POST"], include_in_schema=False)
app.add_api_route("/logout", auth.logout_handler, methods=["GET", "POST"], include_in_schema=False)

MAX_UPLOAD = 25 * 1024 * 1024  # 25 MB per file


@app.get("/api/me")
def api_me():
    return {"auth": auth.auth_enabled()}


async def read_limited(f: UploadFile) -> bytes:
    data = await f.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, f"{f.filename}: file terlalu besar (maks {MAX_UPLOAD // 1048576} MB)")
    return data


# ---------- helpers ----------
def rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


def since(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


# ---------- settings ----------
@app.get("/api/settings")
def api_settings():
    c = get_db()
    return get_settings(c)


@app.put("/api/settings")
def api_settings_put(body: dict):
    c = get_db()
    try:
        s = save_settings(c, body)
    except (TypeError, ValueError):
        raise HTTPException(400, "Nilai pengaturan harus berupa angka")
    n = metrics.recompute_loads(c, s)
    return {"settings": s, "activities_recomputed": n}


# ---------- data ----------
@app.get("/api/activities")
def api_activities(days: int = 60, start: str | None = None, end: str | None = None):
    c = get_db()
    if start and end:  # rentang tanggal eksplisit (kalender) — tidak dibatasi 'days'
        return rows(c.execute(f"SELECT {ACT_COLS} FROM activities WHERE day>=? AND day<=? ORDER BY start_time DESC",
                              (start[:10], end[:10])))
    return rows(c.execute(f"SELECT {ACT_COLS} FROM activities WHERE day>=? ORDER BY start_time DESC", (since(days),)))


@app.get("/api/activity/{act_id}")
def api_activity(act_id: int, refresh: int = 0):
    c = get_db()
    r = c.execute(f"SELECT {ACT_COLS} FROM activities WHERE id=?", (act_id,)).fetchone()
    if not r:
        raise HTTPException(404, "Aktivitas tidak ditemukan")
    a = dict(r)
    detail, err = None, None
    if a["source"] == "garmin" and a["ext_id"]:
        try:
            detail = garmin_sync.fetch_activity_detail(c, a["ext_id"], refresh=bool(refresh))
        except Exception as e:  # noqa: BLE001
            err = f"Detail dari Garmin gagal diambil ({type(e).__name__}). Token mungkin kedaluwarsa."
    else:
        err = "Detail rinci hanya tersedia untuk aktivitas dari Garmin."
    return {"activity": a, "detail": detail, "error": err}


@app.get("/api/history")
def api_history():
    c = get_db()
    s = get_settings(c)
    return {"records": history.records(c), "trend": history.yearly(c), "analysis": history.analysis(c, s), "status": history.status(c)}


@app.get("/api/totals")
def api_totals(start: str, end: str):
    c = get_db()
    try:
        date.fromisoformat(start[:10]); date.fromisoformat(end[:10])
    except ValueError:
        raise HTTPException(400, "Tanggal harus YYYY-MM-DD")
    return history.totals(c, get_settings(c), start[:10], end[:10])


@app.get("/api/routes/similar")
def api_routes_similar():
    return history.similar_routes(get_db())


@app.get("/api/calendar/weeks")
def api_calendar_weeks(start: str, end: str):
    """Ringkasan per minggu (Senin) untuk kalender: waktu, load, rencana, fitness/fatigue/form/ramp."""
    c = get_db()
    s = get_settings(c)
    d0 = date.fromisoformat(start[:10]); d1 = date.fromisoformat(end[:10])
    pm = {r["date"]: r for r in metrics.pmc(c, s, 3650)}
    acts = c.execute("SELECT day,duration_s,load,distance_m FROM activities WHERE day>=? AND day<=?", (d0.isoformat(), d1.isoformat())).fetchall()
    plan = c.execute("SELECT day,target_load FROM planned WHERE day>=? AND day<=?", (d0.isoformat(), d1.isoformat())).fetchall()
    out = []
    mon = d0 - timedelta(days=d0.weekday())
    while mon <= d1:
        sun = mon + timedelta(days=6)
        a = [x for x in acts if mon.isoformat() <= x["day"] <= sun.isoformat()]
        pl = [x for x in plan if mon.isoformat() <= x["day"] <= sun.isoformat()]
        end_k = min(sun, date.today()).isoformat()
        prev_k = (mon - timedelta(days=1)).isoformat()
        cur = pm.get(end_k) if sun.isoformat() >= mon.isoformat() and mon <= date.today() else None
        prv = pm.get(prev_k)
        out.append({"week_start": mon.isoformat(), "sessions": len(a), "dur_s": round(sum(x["duration_s"] or 0 for x in a)),
                    "dist_m": round(sum(x["distance_m"] or 0 for x in a)), "load": round(sum(x["load"] or 0 for x in a)),
                    "planned_load": round(sum(x["target_load"] or 0 for x in pl)),
                    "fitness": cur["ctl"] if cur else None, "fatigue": cur["atl"] if cur else None, "form": cur["tsb"] if cur else None,
                    "ramp": round(cur["ctl"] - prv["ctl"], 1) if cur and prv else None})
        mon += timedelta(days=7)
    return out


@app.get("/api/wellness")
def api_wellness(days: int = 60, start: str | None = None, end: str | None = None):
    c = get_db()
    if start and end:
        return rows(c.execute("SELECT * FROM wellness WHERE day>=? AND day<=? ORDER BY day", (start[:10], end[:10])))
    return rows(c.execute("SELECT * FROM wellness WHERE day>=? ORDER BY day", (since(days),)))


@app.get("/api/pmc")
def api_pmc(days: int = 180):
    c = get_db()
    return metrics.pmc(c, get_settings(c), days)


@app.get("/api/weekly")
def api_weekly(weeks: int = 12):
    c = get_db()
    return metrics.weekly_totals(c, weeks)


@app.get("/api/summary")
def api_summary():
    c = get_db()
    s = get_settings(c)
    pm = metrics.pmc(c, s, 30)
    last = pm[-1] if pm else None
    w = c.execute("SELECT * FROM wellness ORDER BY day DESC LIMIT 1").fetchone()
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)
    plan = rows(c.execute("SELECT * FROM planned WHERE day BETWEEN ? AND ? ORDER BY day", (monday.isoformat(), sunday.isoformat())))
    done = rows(c.execute("SELECT * FROM activities WHERE day BETWEEN ? AND ? ORDER BY day", (monday.isoformat(), sunday.isoformat())))
    nxt = c.execute("SELECT * FROM planned WHERE kind='race' AND day>=? ORDER BY day LIMIT 1", (today.isoformat(),)).fetchone()
    return {
        "pmc": last, "wellness": dict(w) if w else None, "week_planned": plan, "week_done": done,
        "week_target_load": round(sum(p["target_load"] or 0 for p in plan)),
        "week_done_load": round(sum(a["load"] or 0 for a in done)),
        "next_race": dict(nxt) if nxt else None,
    }


# ---------- performa (kebugaran, zona, pemulihan) ----------
def _garmin_profile(c) -> dict | None:
    r = c.execute("SELECT v FROM kv WHERE k='garmin_profile'").fetchone()
    try:
        return json.loads(r["v"]) if r else None
    except Exception:  # noqa: BLE001
        return None


@app.get("/api/performance")
def api_performance():
    c = get_db()
    s = get_settings(c)
    pm = metrics.pmc(c, s, 60)
    return {
        "fitness": performance.estimate_vdot(c, s),
        "recovery": performance.recovery(c),
        "load": performance.load_status(pm),
        "garmin": _garmin_profile(c),
    }


class ResultReq(BaseModel):
    distance_km: float
    time_s: float


@app.post("/api/performance/vdot")
def api_vdot_from_result(req: ResultReq):
    try:
        return performance.vdot_from_result(req.distance_km, req.time_s)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/zones")
def api_zones(weeks: int = 8):
    c = get_db()
    return performance.weekly_zones(c, get_settings(c), max(1, min(weeks, 26)))


# ---------- sync & import ----------
class SyncReq(BaseModel):
    days: int = 30


@app.post("/api/sync/garmin")
def api_sync_garmin(req: SyncReq):
    c = get_db()
    s = get_settings(c)
    try:
        n = garmin_sync.sync_activities(c, s, req.days)
        w = garmin_sync.sync_wellness(c, min(req.days, 30))
        try:
            w["profile"] = garmin_sync.sync_profile(c)["applied"]
            metrics.recompute_loads(c, get_settings(c))
        except Exception:  # noqa: BLE001
            pass  # profil bersifat tambahan; jangan gagalkan sinkron
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Sync Garmin gagal: {e}. Jalankan `srama-garmin-login` bila token kedaluwarsa.")
    return {"activities": n, **w}


@app.post("/api/import/fit")
async def api_import_fit(source: str = "file", files: list[UploadFile] = File(...)):
    c = get_db()
    s = get_settings(c)
    added, skipped, errs = 0, 0, []
    for f in files:
        try:
            a = importers.parse_fit(await read_limited(f))
            if not a:
                skipped += 1
                continue
            a.update(source=source, day=a["start_time"][:10])
            a["load"] = metrics.activity_load(a, s)
            cur = c.execute(
                """INSERT OR IGNORE INTO activities(source,ext_id,start_time,day,sport,name,distance_m,duration_s,elev_gain_m,avg_hr,max_hr,calories,load,hr_hist)
                   VALUES(:source,:ext_id,:start_time,:day,:sport,:name,:distance_m,:duration_s,:elev_gain_m,:avg_hr,:max_hr,:calories,:load,:hr_hist)""", a)
            added += cur.rowcount
            skipped += 0 if cur.rowcount else 1
        except Exception as e:  # noqa: BLE001
            errs.append(f"{f.filename}: {e}")
    c.commit()
    return {"added": added, "skipped": skipped, "errors": errs}


# ---------- planned workouts / calendar ----------
class Planned(BaseModel):
    day: str
    title: str
    sport: str = "running"
    kind: str = "easy"
    duration_min: float = 0
    target_load: float = 0
    steps: list = []
    notes: str = ""


def _step_minutes(steps: list) -> float:
    tot = 0.0
    for st in steps:
        tot += float(st.get("min") or 0) * float(st.get("reps") or 1)
    return tot


@app.get("/api/planned")
def api_planned(start: str, end: str):
    c = get_db()
    r = rows(c.execute("SELECT * FROM planned WHERE day BETWEEN ? AND ? ORDER BY day", (start, end)))
    for x in r:
        x["steps"] = json.loads(x["steps"] or "[]")
    return r


@app.post("/api/planned")
def api_planned_add(p: Planned):
    c = get_db()
    if not p.duration_min and p.steps:
        p.duration_min = _step_minutes(p.steps)
    cur = c.execute("INSERT INTO planned(day,title,sport,kind,duration_min,target_load,steps,notes) VALUES(?,?,?,?,?,?,?,?)",
                    (p.day, p.title, p.sport, p.kind, p.duration_min, p.target_load, json.dumps(p.steps), p.notes))
    c.commit()
    return {"id": cur.lastrowid}


@app.put("/api/planned/{pid}")
def api_planned_put(pid: int, p: Planned):
    c = get_db()
    if not p.duration_min and p.steps:
        p.duration_min = _step_minutes(p.steps)
    c.execute("UPDATE planned SET day=?,title=?,sport=?,kind=?,duration_min=?,target_load=?,steps=?,notes=? WHERE id=?",
              (p.day, p.title, p.sport, p.kind, p.duration_min, p.target_load, json.dumps(p.steps), p.notes, pid))
    c.commit()
    return {"ok": True}


@app.delete("/api/planned/{pid}")
def api_planned_del(pid: int):
    c = get_db()
    c.execute("DELETE FROM planned WHERE id=?", (pid,))
    c.commit()
    return {"ok": True}


@app.get("/api/planned/{pid}/export", response_class=PlainTextResponse)
def api_planned_export(pid: int):
    c = get_db()
    r = c.execute("SELECT * FROM planned WHERE id=?", (pid,)).fetchone()
    if not r:
        raise HTTPException(404)
    lines = [f"{r['title']}  ({r['day']})", f"Durasi: {r['duration_min']:.0f} menit | Target load: {r['target_load']:.0f}", ""]
    for st in json.loads(r["steps"] or "[]"):
        rep = f"{st['reps']}x " if st.get("reps", 1) > 1 else ""
        lines.append(f"- {st.get('kind', '')}: {rep}{st.get('min', 0)} menit  {st.get('target', '')}")
    if r["notes"]:
        lines += ["", r["notes"]]
    return "\n".join(lines)


# ---------- plans ----------
class PlanReq(BaseModel):
    name: str
    race_date: str
    distance_km: float
    elev_gain_m: float = 0
    days_per_week: int = 5
    long_day: str = "sat"
    strength_days: int = 1
    recovery_every: int = 4
    recovery_drop_pct: float = 25
    save: bool = False


@app.post("/api/plans/generate")
def api_plan_generate(req: PlanReq):
    c = get_db()
    pm = metrics.pmc(c, get_settings(c), 30)
    ctl = pm[-1]["ctl"] if pm else 20.0
    try:
        out = planner.generate(req.name, req.race_date, req.distance_km, req.elev_gain_m, req.days_per_week,
                               req.long_day, ctl, strength_days=req.strength_days,
                               recovery_every=max(0, min(req.recovery_every, 8)),
                               recovery_drop=max(0.0, min(req.recovery_drop_pct, 50.0)) / 100)
    except ValueError as e:
        raise HTTPException(400, str(e))
    out["current_ctl"] = ctl
    if req.save:
        cur = c.execute("INSERT INTO plans(name,race_date,distance_km,elev_gain_m,created) VALUES(?,?,?,?,?)",
                        (req.name, req.race_date, req.distance_km, req.elev_gain_m, datetime.now().isoformat(timespec="seconds")))
        pid = cur.lastrowid
        for s in out["sessions"]:
            c.execute("INSERT INTO planned(plan_id,day,title,sport,kind,duration_min,target_load,steps,notes) VALUES(?,?,?,?,?,?,?,?,?)",
                      (pid, s["day"], s["title"], s["sport"], s["kind"], s["duration_min"], s["target_load"], json.dumps(s["steps"]), s["notes"]))
        c.commit()
        out["plan_id"] = pid
    return out


@app.get("/api/plans")
def api_plans():
    c = get_db()
    return rows(c.execute("SELECT * FROM plans ORDER BY race_date"))


@app.delete("/api/plans/{pid}")
def api_plan_del(pid: int):
    c = get_db()
    c.execute("DELETE FROM planned WHERE plan_id=?", (pid,))
    c.execute("DELETE FROM plans WHERE id=?", (pid,))
    c.commit()
    return {"ok": True}


# ---------- courses ----------
@app.get("/api/courses")
def api_courses():
    c = get_db()
    return rows(c.execute("SELECT id,name,distance_km,gain_m,loss_m,created FROM courses ORDER BY id DESC"))


@app.post("/api/courses")
async def api_course_add(file: UploadFile = File(...)):
    data = await read_limited(file)
    try:
        info = importers.parse_gpx(data, os.path.splitext(file.filename or "Rute")[0])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"GPX tidak valid: {e}")
    c = get_db()
    cur = c.execute("INSERT INTO courses(name,distance_km,gain_m,loss_m,points,gpx,created) VALUES(?,?,?,?,?,?,?)",
                    (info["name"], info["distance_km"], info["gain_m"], info["loss_m"], info["points"], data.decode("utf-8", "ignore"),
                     datetime.now().isoformat(timespec="seconds")))
    c.commit()
    return {"id": cur.lastrowid, **{k: v for k, v in info.items() if k != "points"}}


@app.get("/api/courses/{cid}")
def api_course(cid: int):
    c = get_db()
    r = c.execute("SELECT id,name,distance_km,gain_m,loss_m,points FROM courses WHERE id=?", (cid,)).fetchone()
    if not r:
        raise HTTPException(404)
    d = dict(r)
    d["points"] = json.loads(d["points"])
    return d


@app.get("/api/courses/{cid}/gpx")
def api_course_gpx(cid: int):
    c = get_db()
    r = c.execute("SELECT name,gpx FROM courses WHERE id=?", (cid,)).fetchone()
    if not r:
        raise HTTPException(404)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", r["name"] or "rute").strip("._") or "rute"
    return PlainTextResponse(r["gpx"], media_type="application/gpx+xml",
                             headers={"Content-Disposition": f'attachment; filename="{safe}.gpx"'})


@app.delete("/api/courses/{cid}")
def api_course_del(cid: int):
    c = get_db()
    c.execute("DELETE FROM courses WHERE id=?", (cid,))
    c.commit()
    return {"ok": True}


# ---------- UI ----------
@app.get("/")
def index():
    return FileResponse(os.path.join(HERE, "static", "index.html"))


app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")


def main() -> None:
    import uvicorn

    host = os.environ.get("SRAMA_HOST", "127.0.0.1")
    if host not in ("127.0.0.1", "localhost", "::1") and not auth.auth_enabled():
        raise SystemExit("SRAMA_HOST bukan localhost tetapi SRAMA_PASSWORD belum diatur. Atur sandi dulu:\n"
                         "  PowerShell:  $env:SRAMA_PASSWORD='sandi-panjang-kamu'")
    uvicorn.run(app, host=host, port=int(os.environ.get("SRAMA_PORT", "8765")))


def garmin_login() -> None:
    garmin_sync.login_cli()
