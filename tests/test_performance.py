import json
from datetime import date, datetime, timedelta

import pytest

from srama import db, metrics, performance as P


def test_vdot_matches_daniels_tables():
    # Tabel Daniels, VDOT 50: 5K 19:57, 10K 41:21, half 1:31:35, maraton 3:10:49 (toleransi 1%)
    exp = {5000: 19 * 60 + 57, 10000: 41 * 60 + 21, 21097.5: 91 * 60 + 35, 42195: 190 * 60 + 49}
    for d, t in exp.items():
        assert P.race_time_s(50, d) == pytest.approx(t, rel=0.01)
        assert P.vdot_from_race(d, t) == pytest.approx(50, abs=0.6)


def test_race_time_monotonic():
    t = [P.race_time_s(v, 10000) for v in (35, 40, 45, 50, 55)]
    assert t == sorted(t, reverse=True)


def test_vdot_from_result_validation():
    assert P.vdot_from_result(10, 3000)["vdot"] == pytest.approx(P.vdot_from_race(10000, 3000), abs=0.1)
    with pytest.raises(ValueError):
        P.vdot_from_result(0, 100)
    with pytest.raises(ValueError):
        P.vdot_from_result(100, 100000)


def test_zone_bounds_and_classification():
    b = P.zone_bounds(165)
    assert b == [134, 147, 153, 165]
    assert [P.zone_of(h, b) for h in (120, 140, 150, 160, 170)] == [0, 1, 2, 3, 4]


def test_activity_zones_hist_vs_avg():
    z, est = P.activity_zones(json.dumps({"120": 600, "170": 300}), 140, 900, 165)
    assert z[0] == 600 and z[4] == 300 and est is False
    z, est = P.activity_zones(None, 140, 1800, 165)
    assert z[1] == 1800 and est is True


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    return db.get_db()


def add(c, day, start, dur_min, load, sport="running", dist=0, hr=None, gain=0, hist=None, name="x"):
    c.execute("INSERT INTO activities(source,ext_id,start_time,day,sport,name,distance_m,duration_s,elev_gain_m,avg_hr,load,hr_hist) "
              "VALUES('t',?,?,?,?,?,?,?,?,?,?,?)", (f"{day}{start}", f"{day} {start}", day, sport, name, dist, dur_min * 60, gain, hr, load, hist))
    c.commit()


def test_estimate_vdot_needs_runs(conn):
    s = db.get_settings(conn)
    assert P.estimate_vdot(conn, s)["vdot"] is None
    today = date.today()
    for i in range(3):
        d = (today - timedelta(days=3 + i * 3)).isoformat()
        add(conn, d, "07:00:00", 40, 60, dist=7300, hr=152)  # 5:29/km, %HRR ~ 0.75
    r = P.estimate_vdot(conn, s)
    assert r["n_runs"] == 3 and 38 <= r["vdot"] <= 46
    assert [p["label"] for p in r["predictions"]] == ["5K", "10K", "Half", "Maraton"]
    s["vo2max_manual"] = 52
    assert P.estimate_vdot(conn, s)["source"] == "manual"


def test_estimate_ignores_easy_and_non_run(conn):
    s = db.get_settings(conn)
    d = (date.today() - timedelta(days=2)).isoformat()
    add(conn, d, "07:00:00", 40, 30, dist=6000, hr=120)            # terlalu santai (%HRR < 0.7)
    add(conn, d, "09:00:00", 40, 60, sport="cycling", dist=20000, hr=150)
    assert P.estimate_vdot(conn, s)["vdot"] is None


def test_weekly_zones_and_hint(conn):
    s = db.get_settings(conn)
    d = date.today().isoformat()
    add(conn, d, "06:00:00", 60, 50, hr=130, hist=json.dumps({"125": 3000, "170": 600}))
    z = P.weekly_zones(conn, s, 4)
    assert z["total_pct"][0] > 80 and z["estimated_share_pct"] == 0
    assert "80/20" in z["hint"]
    add(conn, d, "18:00:00", 60, 60, hr=150)  # tanpa histogram -> estimasi, Z3
    z = P.weekly_zones(conn, s, 4)
    assert z["estimated_share_pct"] > 0


def test_recovery_queue(conn):
    now = datetime(2026, 12, 5, 12, 0)
    assert P.recovery(conn, now)["hours_left"] == 0
    add(conn, "2026-12-05", "10:00:00", 60, 100)   # selesai 11:00, demand 40 j, lewat 1 j
    r = P.recovery(conn, now)
    assert r["hours_left"] == 39 and r["ready_at"].startswith("2026-12-07")
    add(conn, "2026-12-05", "11:30:00", 30, 50)    # sesi kedua menumpuk
    assert P.recovery(conn, now)["hours_left"] > 39
    assert P.recovery(conn, datetime(2026, 12, 20, 12, 0))["hours_left"] == 0


def test_load_status_labels():
    base = [{"date": (date(2026, 12, 5) - timedelta(days=i)).isoformat(), "ctl": 50 - i * 0.2, "atl": 60, "tsb": -5, "load": 0} for i in range(10)][::-1]
    st = P.load_status(base)
    assert st["ratio"] == pytest.approx(60 / 50, abs=0.01) and st["ratio_label"].startswith("Optimal")
    assert st["ramp_per_week"] == pytest.approx(1.4, abs=0.2) and st["ramp_label"].startswith("Wajar")
    assert P.load_status([]) == {}


def test_fit_import_end_to_end():
    import os

    from fastapi.testclient import TestClient

    from srama import app as appmod

    cl = TestClient(appmod.app)
    path = os.path.join(os.path.dirname(__file__), "data", "run_20min.fit")
    r = cl.post("/api/import/fit?source=file", files=[("files", ("run.fit", open(path, "rb").read()))])
    assert r.status_code == 200 and r.json()["added"] + r.json()["skipped"] == 1, r.text
    acts = cl.get("/api/activities?days=4000").json()
    assert "hr_hist" not in acts[0]  # histogram tidak dikirim ke daftar aktivitas
    c = db.get_db()
    h = json.loads(c.execute("SELECT hr_hist FROM activities WHERE ext_id LIKE '20261201%'").fetchone()["hr_hist"])
    assert h == {"130": 599, "150": 299, "172": 300}  # jeda 60 detik tidak ikut terhitung
    z, est = P.activity_zones(json.dumps(h), 145, 1200, 165)
    assert est is False and z[0] == 599 and z[1] == 0 and z[2] == 299 and z[4] == 300
    assert cl.get("/api/performance").status_code == 200 and cl.get("/api/zones?weeks=500").status_code == 200
    assert cl.post("/api/performance/vdot", json={"distance_km": 10, "time_s": 3000}).json()["vdot"] == pytest.approx(40.0, abs=0.3)
    assert cl.post("/api/performance/vdot", json={"distance_km": 0, "time_s": 3000}).status_code == 400


def test_garmin_zone_conversion():
    from srama.garmin_sync import _zones_to_hist

    z = [{"zoneNumber": 1, "secsInZone": 300, "zoneLowBoundary": 100}, {"zoneNumber": 2, "secsInZone": 600, "zoneLowBoundary": 120},
         {"zoneNumber": 3, "secsInZone": 0, "zoneLowBoundary": 140}]
    assert _zones_to_hist(z) == {"110": 300, "130": 600}
    assert _zones_to_hist(None) is None and _zones_to_hist([]) is None


def test_old_db_gets_migrated(tmp_path, monkeypatch):
    import sqlite3

    old = tmp_path / "old.db"
    k = sqlite3.connect(old)
    k.execute("CREATE TABLE activities (id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL, ext_id TEXT, start_time TEXT NOT NULL, "
              "day TEXT NOT NULL, sport TEXT, name TEXT, distance_m REAL, duration_s REAL, elev_gain_m REAL, avg_hr REAL, max_hr REAL, "
              "calories REAL, load REAL, UNIQUE(source, ext_id))")
    k.execute("INSERT INTO activities(source,ext_id,start_time,day) VALUES('x','1','2026-01-01 06:00:00','2026-01-01')")
    k.commit(); k.close()
    monkeypatch.setattr(db, "DB_PATH", str(old))
    c = db.get_db()
    assert "hr_hist" in {r["name"] for r in c.execute("PRAGMA table_info(activities)")}
    assert c.execute("SELECT COUNT(*) n FROM activities").fetchone()["n"] == 1


def test_sync_profile_applies_garmin_values(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "p.db"))
    from srama import garmin_sync as G

    class F:
        def get_lactate_threshold(self, latest=True):
            return {"speed_and_heart_rate": {"heartRate": 177, "speed": 0.32}}
        def get_heart_rate_zones(self):
            return [{"sport": "DEFAULT", "maxHeartRateUsed": 191}]
        def get_race_predictions(self):
            return {"time10K": 3413}
        def get_max_metrics_latest(self):
            return [{"generic": {"vo2MaxPreciseValue": 47.3}}]

    c = db.get_db()
    r = G.sync_profile(c, F())
    assert r["applied"]["lthr"] == 177 and r["applied"]["max_hr"] == 191
    assert db.get_settings(c)["lthr"] == 177 and r["profile"]["vo2max"] == 47.3


def test_history_records_and_yearly(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "h.db"))
    from srama import history
    c = db.get_db()
    ins = "INSERT INTO activities(source,ext_id,start_time,day,sport,name,distance_m,duration_s,elev_gain_m,avg_hr,load) VALUES('garmin',?,?,?,?,?,?,?,?,?,?)"
    c.execute(ins, ("1", "2024-03-01 06:00:00", "2024-03-01", "running", "10K", 10010, 3000, 50, 150, 60))
    c.execute(ins, ("2", "2024-05-01 06:00:00", "2024-05-01", "trail_running", "Trail", 30000, 14000, 1800, 140, 150))
    c.execute(ins, ("3", "2025-01-01 06:00:00", "2025-01-01", "road_biking", "Ride", 120000, 18000, 900, 130, 200))
    c.commit()
    r = history.records(c)
    k = {x["key"]: x for x in r["records"]}
    assert k["longest_run"]["activity"]["name"] == "Trail" and k["longest_ride"]["value"] == 120000
    assert k["climb_any"]["value"] == 1800
    e = {x["key"]: x for x in r["efforts"]}
    assert e["10k"]["full_activity"]["time_s"] == 3000 and e["5k"]["full_activity"] is None
    y = {x["period"]: x for x in history.yearly(c)["years"]}
    assert y["2024"]["sessions"] == 2 and y["2025"]["ride_km"] == 120.0
    assert history.status(c)["activities"]["n"] == 3
    history.analysis(c, db.get_settings(c))


def test_fetch_activity_detail_parses_garmin_shapes(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "d.db"))
    from srama import garmin_sync as G

    class F:
        def get_activity(self, i):
            return {"activityName": "Run", "activityTypeDTO": {"typeKey": "running"},
                    "summaryDTO": {"distance": 5000, "averageHR": 150, "elevationGain": 40}}
        def get_activity_splits(self, i):
            return {"lapDTOs": [{"distance": 1000, "duration": 300, "averageHR": 150, "elevationGain": 5}]}
        def get_activity_details(self, i, maxchart=0, maxpoly=0):
            return {"metricDescriptors": [{"metricsIndex": 0, "key": "sumDistance"}, {"metricsIndex": 1, "key": "directHeartRate"},
                                          {"metricsIndex": 2, "key": "directSpeed"}, {"metricsIndex": 3, "key": "directElevation"}],
                    "activityDetailMetrics": [{"metrics": [d, 140 + d / 100, 3.3, 100 + d / 50]} for d in range(0, 5000, 50)],
                    "geoPolylineDTO": {"polyline": [{"lat": -7.6 + i / 1e4, "lon": 110.4} for i in range(50)]}}

    c = db.get_db()
    d = G.fetch_activity_detail(c, "123", F())
    assert d["summary"]["distance"] == 5000 and d["splits"][0]["pace"] == 300
    assert len(d["series"]["km"]) == 100 and d["series"]["pace"][0] == 303 and len(d["track"]) == 50
    assert G.fetch_activity_detail(c, "123", None) == d  # dari cache, tanpa klien Garmin


def test_totals_zones_and_similar_routes(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    from srama import history
    c = db.get_db()
    ins = ("INSERT INTO activities(source,ext_id,start_time,day,sport,name,distance_m,duration_s,elev_gain_m,avg_hr,load,"
           "start_lat,start_lon,end_lat,end_lon) VALUES('garmin',?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
    for i, (d, dist) in enumerate([("2026-01-05", 10000), ("2026-02-05", 10300), ("2026-03-05", 21000)]):
        c.execute(ins, (str(i), d + " 06:00:00", d, "running", "Loop A", dist, 3000, 80, 150, 60, -7.6, 110.4, -7.6, 110.4))
    c.commit()
    t = history.totals(c, db.get_settings(c), "2026-01-01", "2026-12-31")
    assert t["activities"] == 3 and t["weeks_active"] == 3 and len(t["zones"]["seconds"]) == 7
    assert abs(sum(t["zones"]["pct"]) - 100) < 0.5
    rs = history.similar_routes(c)
    assert rs["clusters"][0]["n"] == 2 and rs["with_coords"] == 3
    assert history.classify(60.1, 35.6, 4.3)[0] == "Pyramidal"
    assert history.classify(80, 5, 15)[0] == "Polarized"
