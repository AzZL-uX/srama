import json
import math
from datetime import date, timedelta

import pytest

from srama import db, metrics

S = dict(db.DEFAULT_SETTINGS)  # rest 55, lthr 165, max 185


def test_one_hour_at_lthr_is_100():
    a = {"sport": "cycling", "duration_s": 3600, "avg_hr": 165}
    assert metrics.activity_load(a, S) == pytest.approx(100, abs=0.1)
    hist = {"sport": "cycling", "duration_s": 3600, "avg_hr": 120, "hr_hist": json.dumps({"165": 3600})}
    assert metrics.activity_load(hist, S) == pytest.approx(100, abs=0.1)  # histogram menggantikan HR rata-rata


def test_hrss_is_convex_in_intensity():
    f = lambda hr: metrics.hrss({"duration_s": 3600, "avg_hr": hr}, S)
    assert f(120) < f(140) < f(165) < f(180)
    assert f(180) / f(165) > 1.15  # eksponensial: naik lebih cepat dari linear
    assert f(140) < 70 and f(120) < 35


def test_histogram_captures_intervals_that_average_hides():
    steady = {"duration_s": 3600, "avg_hr": 150}
    mixed = {"duration_s": 3600, "avg_hr": 150, "hr_hist": json.dumps({"120": 1800, "180": 1800})}
    assert metrics.hrss(mixed, S) > metrics.hrss(steady, S)


def test_female_coefficients_and_no_hr_fallback():
    fs = {**S, "trimp_female": 1}
    a = {"duration_s": 3600, "avg_hr": 165}
    assert metrics.hrss(a, fs) == pytest.approx(100, abs=0.1)  # dinormalisasi ke LTHR
    assert metrics.hrss(a, {**S, "max_hr": 50}) is None
    assert metrics.activity_load({"sport": "running", "duration_s": 3600}, S) == S["default_load_per_hour"]


def test_elevation_bonus_only_for_run_like():
    base = {"duration_s": 3600, "avg_hr": 150, "elev_gain_m": 500}
    run = metrics.activity_load({**base, "sport": "trail_running"}, S)
    bike = metrics.activity_load({**base, "sport": "cycling"}, S)
    assert run - bike == pytest.approx(5.0, abs=0.1)


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "l.db"))
    return db.get_db()


def _pmc(conn, **over):
    s = {**db.get_settings(conn), **over}
    return metrics.pmc(conn, s, 60)


def test_pmc_linear_vs_exponential(conn):
    d = (date.today() - timedelta(days=10)).isoformat()
    conn.execute("INSERT INTO activities(source,ext_id,start_time,day,load) VALUES('t','1',?,?,100)", (d + " 06:00:00", d))
    conn.commit()
    lin, exp = _pmc(conn), _pmc(conn, pmc_exp=1)
    # hari pertama: ATL = 100/7 (linear) vs 100*(1-e^(-1/7)) (eksponensial)
    assert lin[0]["atl"] == pytest.approx(100 / 7, abs=0.1)
    assert exp[0]["atl"] == pytest.approx(100 * (1 - math.exp(-1 / 7)), abs=0.1)
    assert lin[0]["ctl"] == pytest.approx(100 / 42, abs=0.1)
    # form = CTL kemarin - ATL kemarin
    assert lin[1]["tsb"] == pytest.approx(lin[0]["ctl"] - lin[0]["atl"], abs=0.11)
    # tanpa latihan lagi, keduanya meluruh dan ATL turun lebih cepat dari CTL
    assert lin[-1]["atl"] / lin[0]["atl"] < lin[-1]["ctl"] / lin[0]["ctl"] < 1


def test_recompute_uses_histogram(conn):
    d = date.today().isoformat()
    conn.execute("INSERT INTO activities(source,ext_id,start_time,day,sport,duration_s,avg_hr,hr_hist,load) VALUES('t','2',?,?,'cycling',3600,120,?,0)",
                 (d + " 06:00:00", d, json.dumps({"165": 3600})))
    conn.commit()
    metrics.recompute_loads(conn, db.get_settings(conn))
    assert conn.execute("SELECT load FROM activities").fetchone()["load"] == pytest.approx(100, abs=0.2)


def test_activities_date_range():
    from fastapi.testclient import TestClient
    from srama import app as appmod
    client = TestClient(appmod.app, follow_redirects=False)
    from srama.db import get_db
    c = get_db()
    c.execute("INSERT INTO activities(source,ext_id,start_time,day,sport,duration_s,avg_hr,load) "
              "VALUES('garmin','old1','2020-04-10T07:00:00','2020-04-10','running',3600,150,50)")
    c.commit()
    r = client.get("/api/activities?start=2020-04-01&end=2020-04-30")
    assert r.status_code == 200 and [a["day"] for a in r.json()] == ["2020-04-10"]
