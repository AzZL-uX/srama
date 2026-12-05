"""Login satu akun untuk SRAMA.

Aturan:
- SRAMA_PASSWORD diisi  -> semua halaman dan /api butuh login (cookie sesi bertanda tangan).
- SRAMA_PASSWORD kosong -> mode terbuka, HANYA untuk akses langsung dari localhost.
  Jika ada header proxy (X-Forwarded-For dll), permintaan ditolak (503) supaya
  aplikasi tidak terbuka ke internet tanpa sandi lewat reverse proxy.
- SRAMA_SECRET (opsional) menandatangani cookie; bila kosong dibuat otomatis di ~/.srama/secret.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time
from html import escape

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

COOKIE = "srama_session"
SESSION_SECONDS = 14 * 24 * 3600
MAX_FAILS = 5
LOCK_SECONDS = 300

_fails: dict[str, list[float]] = {}
_secret_cache: bytes | None = None

PROXY_HEADERS = ("x-forwarded-for", "x-forwarded-host", "x-real-ip", "forwarded")


def password() -> str:
    return os.environ.get("SRAMA_PASSWORD", "")


def auth_enabled() -> bool:
    return bool(password())


def _secret() -> bytes:
    global _secret_cache
    if _secret_cache:
        return _secret_cache
    env = os.environ.get("SRAMA_SECRET")
    if env:
        _secret_cache = env.encode()
        return _secret_cache
    path = os.path.expanduser("~/.srama/secret")
    try:
        with open(path, "rb") as f:
            _secret_cache = f.read().strip()
    except FileNotFoundError:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _secret_cache = secrets.token_hex(32).encode()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(_secret_cache)
    return _secret_cache


def _sign(payload: str) -> str:
    # Tanda tangan juga mengikat ke sandi saat ini: mengganti sandi mencabut semua sesi lama.
    key = hashlib.sha256(_secret() + password().encode()).digest()
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def make_token() -> str:
    exp = str(int(time.time()) + SESSION_SECONDS)
    return base64.urlsafe_b64encode(exp.encode()).decode() + "." + _sign(exp)


def valid_token(tok: str | None) -> bool:
    if not tok or "." not in tok:
        return False
    try:
        b, sig = tok.split(".", 1)
        exp = base64.urlsafe_b64decode(b.encode()).decode()
        return hmac.compare_digest(sig, _sign(exp)) and int(exp) > time.time()
    except Exception:  # noqa: BLE001
        return False


def client_ip(request: Request) -> str:
    if os.environ.get("SRAMA_TRUST_PROXY") == "1":
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[0].strip()
    return request.client.host if request.client else "?"


def _locked(ip: str) -> bool:
    now = time.time()
    recent = [t for t in _fails.get(ip, []) if now - t < LOCK_SECONDS]
    _fails[ip] = recent
    return len(recent) >= MAX_FAILS


def _is_https(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


LOGIN_HTML = """<!doctype html><html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>SRAMA - Masuk</title>
<style>
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0f1419;color:#e6edf3;font:15px system-ui,sans-serif}
form{background:#171e26;border:1px solid #2a3441;border-radius:12px;padding:28px;width:min(340px,90vw)}
h1{margin:0 0 4px;font-size:22px}p{margin:0 0 18px;color:#8b98a5;font-size:13px}
input{width:100%;box-sizing:border-box;padding:10px;border-radius:8px;border:1px solid #2a3441;background:#0f1419;color:inherit;font-size:15px}
button{margin-top:14px;width:100%;padding:10px;border:0;border-radius:8px;background:#2ea66f;color:#fff;font-size:15px;cursor:pointer}
.err{color:#ff7b72;font-size:13px;margin-top:10px}
</style></head><body>
<form method="post" action="/login"><h1>SRAMA</h1><p>Masukkan kata sandi.</p>
<input type="password" name="password" placeholder="Kata sandi" autofocus required>
<input type="hidden" name="next" value="__NEXT__">
<button type="submit">Masuk</button>__ERR__</form></body></html>"""


def login_page(error: str = "", next_url: str = "/", status: int = 200) -> HTMLResponse:
    err = f'<div class="err">{escape(error)}</div>' if error else ""
    html = LOGIN_HTML.replace("__ERR__", err).replace("__NEXT__", escape(safe_next(next_url), quote=True))
    return HTMLResponse(html, status_code=status)


def safe_next(n: str | None) -> str:
    # hanya path lokal, cegah open-redirect
    if n and n.startswith("/") and not n.startswith("//") and "\\" not in n:
        return n
    return "/"


async def middleware(request: Request, call_next):
    path = request.url.path
    if not auth_enabled():
        if any(h in request.headers for h in PROXY_HEADERS):
            return JSONResponse(
                {"detail": "SRAMA_PASSWORD belum diatur. Diatur dulu sebelum diakses lewat proxy/internet."},
                status_code=503,
            )
        return await call_next(request)

    if path in ("/login", "/logout"):
        return await call_next(request)
    if valid_token(request.cookies.get(COOKIE)):
        return await call_next(request)
    if path.startswith("/api/"):
        return JSONResponse({"detail": "Perlu login"}, status_code=401)
    return RedirectResponse("/login?next=" + safe_next(path), status_code=303)


async def login_handler(request: Request):
    if not auth_enabled():
        return RedirectResponse("/", status_code=303)
    if request.method == "GET":
        return login_page(next_url=request.query_params.get("next", "/"))
    ip = client_ip(request)
    form = await request.form()
    nxt = str(form.get("next") or "/")
    if _locked(ip):
        return login_page("Terlalu banyak percobaan. Coba lagi beberapa menit lagi.", nxt, 429)
    given = str(form.get("password") or "")
    if hmac.compare_digest(hashlib.sha256(given.encode()).digest(), hashlib.sha256(password().encode()).digest()):
        _fails.pop(ip, None)
        resp = RedirectResponse(safe_next(nxt), status_code=303)
        resp.set_cookie(COOKIE, make_token(), max_age=SESSION_SECONDS, httponly=True,
                        samesite="strict", secure=_is_https(request), path="/")
        return resp
    _fails.setdefault(ip, []).append(time.time())
    return login_page("Kata sandi salah.", nxt, 401)


async def logout_handler(request: Request):
    resp = RedirectResponse("/login" if auth_enabled() else "/", status_code=303)
    resp.delete_cookie(COOKIE, path="/")
    return resp
