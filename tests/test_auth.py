import pytest
from fastapi.testclient import TestClient

from srama import app as appmod
from srama import auth

client = TestClient(appmod.app, follow_redirects=False)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    auth._fails.clear()
    monkeypatch.delenv("SRAMA_PASSWORD", raising=False)
    client.cookies.clear()


def login(pw="rahasia123"):
    return client.post("/login", data={"password": pw, "next": "/"})


def test_open_mode_localhost_ok():
    assert client.get("/api/me").json() == {"auth": False}
    assert client.get("/api/summary").status_code == 200


def test_open_mode_blocks_proxy_traffic():
    r = client.get("/api/summary", headers={"X-Forwarded-For": "1.2.3.4"})
    assert r.status_code == 503


def test_protected_when_password_set(monkeypatch):
    monkeypatch.setenv("SRAMA_PASSWORD", "rahasia123")
    assert client.get("/api/summary").status_code == 401
    r = client.get("/")
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    assert client.get("/static/index.html").status_code == 303


def test_wrong_and_right_password(monkeypatch):
    monkeypatch.setenv("SRAMA_PASSWORD", "rahasia123")
    assert login("salah").status_code == 401
    r = login()
    assert r.status_code == 303 and "srama_session" in r.headers["set-cookie"]
    assert "HttpOnly" in r.headers["set-cookie"] and "SameSite=strict" in r.headers["set-cookie"]
    assert client.get("/api/summary").status_code == 200
    assert client.get("/").status_code == 200
    client.get("/logout")
    assert client.get("/api/summary").status_code == 401


def test_tampered_or_expired_cookie_rejected(monkeypatch):
    monkeypatch.setenv("SRAMA_PASSWORD", "rahasia123")
    login()
    tok = client.cookies.get("srama_session")
    client.cookies.clear()
    client.cookies.set("srama_session", tok[:-3] + "abc")
    assert client.get("/api/summary").status_code == 401
    monkeypatch.setattr(auth, "SESSION_SECONDS", -10)
    client.cookies.clear()
    client.cookies.set("srama_session", auth.make_token())
    assert client.get("/api/summary").status_code == 401


def test_changing_password_revokes_sessions(monkeypatch):
    monkeypatch.setenv("SRAMA_PASSWORD", "rahasia123")
    login()
    monkeypatch.setenv("SRAMA_PASSWORD", "baru456")
    assert client.get("/api/summary").status_code == 401


def test_open_redirect_blocked(monkeypatch):
    monkeypatch.setenv("SRAMA_PASSWORD", "rahasia123")
    r = client.post("/login", data={"password": "rahasia123", "next": "//evil.com"})
    assert r.headers["location"] == "/"
    r = client.post("/login", data={"password": "rahasia123", "next": "https://evil.com"})
    assert r.headers["location"] == "/"


def test_lockout_after_failures(monkeypatch):
    monkeypatch.setenv("SRAMA_PASSWORD", "rahasia123")
    for _ in range(auth.MAX_FAILS):
        assert login("salah").status_code == 401
    assert login("salah").status_code == 429
    assert login().status_code == 429  # sandi benar pun ditolak selama terkunci


def test_upload_limit_and_validation(monkeypatch):
    monkeypatch.setattr(appmod, "MAX_UPLOAD", 10)
    r = client.post("/api/courses", files={"file": ("a.gpx", b"x" * 100)})
    assert r.status_code == 413
    r = client.put("/api/settings", json={"lthr": "abc"})
    assert r.status_code == 400


def test_gpx_download_filename_sanitized():
    gpx = b"""<?xml version="1.0"?><gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>
<trkpt lat="-7.6" lon="110.4"><ele>100</ele></trkpt><trkpt lat="-7.61" lon="110.41"><ele>130</ele></trkpt></trkseg></trk></gpx>"""
    r = client.post("/api/courses", files={"file": ('a"\r\nX-Evil: 1.gpx', gpx)})
    assert r.status_code == 200, r.text
    g = client.get(f"/api/courses/{r.json()['id']}/gpx")
    assert "\n" not in g.headers["content-disposition"] and '"' in g.headers["content-disposition"]
    assert "X-Evil" not in g.headers.keys()


def test_gpx_xml_bomb_rejected():
    bomb = b'<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]><gpx>&b;</gpx>'
    assert client.post("/api/courses", files={"file": ("b.gpx", bomb)}).status_code == 400
