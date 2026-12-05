import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ["SRAMA_DB"] = os.path.join(_tmp, "test.db")
os.environ["SRAMA_SECRET"] = "test-secret"
