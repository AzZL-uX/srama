"""SQLite storage. One file DB, default ~/.srama/srama.db (override: SRAMA_DB)."""
import json
import os
import sqlite3
import threading

_OLD_DB = os.path.expanduser("~/.trainlab/trainlab.db")  # lokasi lama (nama awal TrainLab)
_NEW_DB = os.path.expanduser("~/.srama/srama.db")
DB_PATH = os.path.expanduser(os.environ.get("SRAMA_DB") or (_OLD_DB if os.path.exists(_OLD_DB) and not os.path.exists(_NEW_DB) else _NEW_DB))

DEFAULT_SETTINGS = {
    "rest_hr": 55,          # resting HR (bpm)
    "lthr": 165,            # lactate threshold HR (bpm)
    "max_hr": 185,
    "ctl_days": 42,         # fitness time constant
    "atl_days": 7,          # fatigue time constant
    "elev_load_per_100m": 1.0,   # extra load per 100 m ascent (running/hiking)
    "default_load_per_hour": 40,  # used when an activity has no HR
    "trimp_female": 0,      # 1 = koefisien TRIMP wanita (0,86/1,67), 0 = pria (0,64/1,92)
    "pmc_exp": 0,           # 0 = CTL/ATL gaya Intervals.icu (1/konstanta), 1 = eksponensial
    "garmin_auto": 1,       # 1 = LTHR / HR maks / HR istirahat diambil otomatis dari Garmin saat sinkron
    "vo2max_manual": 0,     # 0 = estimasi otomatis; isi (mis. dari lomba/jam) untuk menimpa
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS activity_detail (ext_id TEXT PRIMARY KEY, json TEXT, fetched TEXT);
CREATE TABLE IF NOT EXISTS activities (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT NOT NULL,            -- garmin | coros | file
  ext_id TEXT,                     -- id at the source (dedupe)
  start_time TEXT NOT NULL,        -- ISO local 'YYYY-MM-DD HH:MM:SS'
  day TEXT NOT NULL,               -- YYYY-MM-DD
  sport TEXT, name TEXT,
  distance_m REAL, duration_s REAL, elev_gain_m REAL,
  avg_hr REAL, max_hr REAL, calories REAL,
  load REAL,
  hr_hist TEXT,                    -- JSON {bpm: detik} untuk distribusi zona
  UNIQUE(source, ext_id)
);
CREATE INDEX IF NOT EXISTS idx_act_day ON activities(day);
CREATE TABLE IF NOT EXISTS wellness (
  day TEXT PRIMARY KEY,
  sleep_s REAL, sleep_score REAL, hrv REAL, hrv_status TEXT, rhr REAL,
  bb_high REAL, bb_low REAL, readiness REAL, stress REAL, steps REAL,
  source TEXT
);
CREATE TABLE IF NOT EXISTS plans (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT, race_date TEXT, distance_km REAL, elev_gain_m REAL, created TEXT
);
CREATE TABLE IF NOT EXISTS planned (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  plan_id INTEGER,
  day TEXT NOT NULL,
  title TEXT, sport TEXT, kind TEXT,        -- easy | long | quality | strength | race | rest
  duration_min REAL, target_load REAL,
  steps TEXT,                               -- JSON list of workout steps
  notes TEXT
);
CREATE INDEX IF NOT EXISTS idx_planned_day ON planned(day);
CREATE TABLE IF NOT EXISTS courses (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT, distance_km REAL, gain_m REAL, loss_m REAL,
  points TEXT,                              -- JSON [[lat,lon,ele],...] (thinned)
  gpx TEXT, created TEXT
);
"""


_local = threading.local()
_schema_done: set[str] = set()


def get_db() -> sqlite3.Connection:
    """Satu koneksi per thread (dipakai ulang), skema dibuat sekali per file DB."""
    path = DB_PATH
    c = getattr(_local, "conn", None)
    if c is not None and getattr(_local, "path", None) == path:
        return c
    os.makedirs(os.path.dirname(path), exist_ok=True)
    c = sqlite3.connect(path, timeout=10)
    c.row_factory = sqlite3.Row
    if path not in _schema_done:
        c.executescript(SCHEMA)
        cols = {r["name"] for r in c.execute("PRAGMA table_info(activities)")}
        for col, typ in (("hr_hist", "TEXT"), ("start_lat", "REAL"), ("start_lon", "REAL"), ("end_lat", "REAL"), ("end_lon", "REAL")):
            if col not in cols:  # migrasi DB lama
                c.execute(f"ALTER TABLE activities ADD COLUMN {col} {typ}")
        c.commit()
        _schema_done.add(path)
    _local.conn, _local.path = c, path
    return c


def get_settings(c: sqlite3.Connection) -> dict:
    s = dict(DEFAULT_SETTINGS)
    for r in c.execute("SELECT key, value FROM settings"):
        try:
            s[r["key"]] = json.loads(r["value"])
        except Exception:  # noqa: BLE001
            pass
    return s


ACT_COLS = "id,source,ext_id,start_time,day,sport,name,distance_m,duration_s,elev_gain_m,avg_hr,max_hr,calories,load"


def save_settings(c: sqlite3.Connection, new: dict) -> dict:
    for k, v in new.items():
        if k in DEFAULT_SETTINGS:
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES (?,?)", (k, json.dumps(float(v))))
    c.commit()
    return get_settings(c)
