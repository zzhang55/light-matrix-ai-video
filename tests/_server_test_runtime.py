"""Process-wide isolation for tests that exercise the real server module.

`server.DB_FILE` is selected when ``server`` is imported.  Test modules must
therefore share one test-owned database path instead of relying on whichever
module happens to import ``server`` first.
"""

from __future__ import annotations

import atexit
import os
import shutil
from pathlib import Path
import uuid


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_DATA_DIR = (PROJECT_ROOT / "data").resolve()
RUNTIME_DB_FILE = (RUNTIME_DATA_DIR / "db.json").resolve()
TEST_ROOT = (PROJECT_ROOT / "runtime" / f"server-tests-{uuid.uuid4().hex}").resolve()
TEST_ROOT.mkdir(parents=True, exist_ok=False)
TEST_DB_FILE = TEST_ROOT / "db.json"

# Never inherit APP_DB_FILE from a developer shell or a previously launched
# app.  A test process owns this path for its entire lifetime.
os.environ["APP_DB_FILE"] = str(TEST_DB_FILE)
# Test fixtures opt into deterministic credentials. Production code has no
# built-in default password and requires explicit local configuration.
os.environ["LIGHT_MATRIX_ADMIN_PASSWORD"] = "admin123"
os.environ["LIGHT_MATRIX_MERCHANT_ACCOUNT"] = "meili001"
os.environ["LIGHT_MATRIX_MERCHANT_PASSWORD"] = "123456"
os.environ["LIGHT_MATRIX_DEBUG_PASSWORD"] = "debug123"

import server as _server


def assert_test_database_isolated() -> Path:
    """Fail before persistence if a test points the server at runtime data."""
    target = Path(_server.DB_FILE).resolve()
    if target == RUNTIME_DB_FILE or target.is_relative_to(RUNTIME_DATA_DIR):
        raise AssertionError(
            f"测试禁止写入真实运行数据库：{target}"
        )
    return target


# `server` may already be present in sys.modules when tests are explicitly
# listed in an unusual order.  Rebinding here closes that import-order hole.
_server.DB_FILE = TEST_DB_FILE
assert_test_database_isolated()

_original_save_db = _server.save_db


def _guarded_save_db(db):
    assert_test_database_isolated()
    return _original_save_db(db)


_server.save_db = _guarded_save_db
server = _server


def reset_server_state():
    """Restore the shared server singleton to a fresh, test-only fixture."""
    os.environ["APP_DB_FILE"] = str(TEST_DB_FILE)
    server.DB_FILE = TEST_DB_FILE
    assert_test_database_isolated()
    with server.LOCK:
        server.RUNTIME_SCOPE_TOKEN = object()
        server.DB = server.seed_db()
        server.SESSIONS.clear()
    return server.DB


atexit.register(shutil.rmtree, TEST_ROOT, True)
