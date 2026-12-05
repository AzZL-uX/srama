"""Fill a SEPARATE demo DB with fake data to try the UI: SRAMA_DB=~/.srama/demo.db srama-demo"""
import json
import math
import random
from datetime import date, timedelta

from . import metrics
from .db import DB_PATH, get_db, get_settings


def main() -> None:
    random.seed(7)
    c = get_db()
    s = get_settings(c)
    today = date.today()
    for i in range(150, -1, -1):
        d = today - timedelta(days=i)
        wd = d.weekday()
        sessions = []
        if wd in (1, 3):
            sessions.append(("running", random.uniform(6, 10), random.uniform(0.7, 1.0), 40, 152))
        if wd == 5:
            sessions.append(("trail_running", random.uniform(12, 24), random.uniform(1.6, 3.0), 700 + random.uniform(0, 500), 148))
        if wd in (0, 4):
            sessions.append(("strength_training", 0, 0.5, 0, 132))
        for k, (sport, km, hrs, elev, hr) in enumerate(sessions):
            a = {"source": "demo", "ext_id": f"{d}-{k}", "start_time": f"{d} 0{6 + k}:00:00", "day": d.isoformat(), "sport": sport,
                 "name": sport, "distance_m": km * 1000, "duration_s": hrs * 3600, "elev_gain_m": elev,
                 "avg_hr": hr + random.uniform(-6, 6), "max_hr": hr + 25, "calories": hrs * 600}
            a["load"] = metrics.activity_load(a, s)
            hist: dict[str, float] = {}
            for _ in range(60):  # sebaran HR di sekitar rata-rata (data palsu untuk demo zona)
                b = str(int(random.gauss(a["avg_hr"], 9)))
                hist[b] = hist.get(b, 0) + a["duration_s"] / 60
            a["hr_hist"] = json.dumps({k: round(v) for k, v in hist.items()})
            c.execute("INSERT OR IGNORE INTO activities(source,ext_id,start_time,day,sport,name,distance_m,duration_s,elev_gain_m,avg_hr,max_hr,calories,load,hr_hist) "
                      "VALUES(:source,:ext_id,:start_time,:day,:sport,:name,:distance_m,:duration_s,:elev_gain_m,:avg_hr,:max_hr,:calories,:load,:hr_hist)", a)
        if i <= 60:
            c.execute("INSERT OR REPLACE INTO wellness(day,sleep_s,sleep_score,hrv,hrv_status,rhr,bb_high,bb_low,readiness,stress,steps,source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                      (d.isoformat(), random.uniform(5.5, 8) * 3600, random.randint(60, 90), 55 + 10 * math.sin(i / 6) + random.uniform(-4, 4),
                       "BALANCED", 52 + random.uniform(-3, 3), random.randint(70, 100), random.randint(5, 30), random.randint(30, 90),
                       random.randint(20, 45), random.randint(4000, 14000), "demo"))
    c.commit()
    print("Demo data written to", DB_PATH)


if __name__ == "__main__":
    main()
