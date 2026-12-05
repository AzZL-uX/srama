"""Titik masuk untuk cPanel "Setup Python App" (Passenger, WSGI). SRAMA adalah aplikasi ASGI (FastAPI),
jadi dibungkus a2wsgi. Tidak dipakai saat menjalankan lokal dengan perintah `srama`."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from a2wsgi import ASGIMiddleware  # noqa: E402

from srama.app import app  # noqa: E402

application = ASGIMiddleware(app)
