"""Login Garmin sekali (interaktif: email, sandi, kode MFA). Jalankan di komputer sendiri:
    pip install garminconnect curl_cffi
    python garmin_login.py
Token disimpan di ~/.garminconnect (unggah folder itu ke server bila perlu).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from srama.garmin_sync import login_cli  # noqa: E402

login_cli()
