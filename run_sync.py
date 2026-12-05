"""Pembungkus untuk sinkron Garmin tanpa terminal (cPanel Cron Jobs / Execute python script).
Contoh: python run_sync.py            -> inkremental
        python run_sync.py --all --since 2018-01-01
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from srama.sync_job import main  # noqa: E402

raise SystemExit(main())
