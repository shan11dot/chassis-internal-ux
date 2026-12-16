"""
Thread-safe PostgreSQL + JSON persistence for testing-helper.
Stores API test runs and generated reports in PostgreSQL (`api_test_runs`)
with automatic local JSON fallback (`testing-helper/data/testing_state.json`).
"""
import json
import os
import sys
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

TESTING_DIR = Path(__file__).resolve().parent
ROOT_DIR = TESTING_DIR.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import db as pg_db  # noqa: E402

DATA_DIR = TESTING_DIR / "data"
STATE_FILE = DATA_DIR / "testing_state.json"
_LOCK = threading.RLock()


def _ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def _load_json_fallback() -> Dict[str, Any]:
    _ensure_dirs()
    if not STATE_FILE.exists():
        return {"runs": []}
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("runs"), list):
            return {"runs": []}
        return data
    except Exception:
        return {"runs": []}


def _save_json_fallback(state: Dict[str, Any]) -> None:
    _ensure_dirs()
    fd, tmp_name = tempfile.mkstemp(dir=str(DATA_DIR), prefix="testing_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, default=str)
        os.replace(tmp_name, STATE_FILE)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def list_test_runs() -> List[Dict[str, Any]]:
    with _LOCK:
        if pg_db.init_db():
            try:
                rows = pg_db.run_psql(
                    "SELECT COALESCE(json_agg(data ORDER BY created_at DESC), '[]'::json) FROM api_test_runs;",
                    expect_json=True,
                )
                if isinstance(rows, list):
                    return rows
            except Exception:
                pass
        return _load_json_fallback().get("runs", [])


def get_test_run(run_id: str) -> Optional[Dict[str, Any]]:
    for r in list_test_runs():
        if r.get("id") == run_id:
            return r
    return None


def save_test_run(run_record: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        run = dict(run_record)
        run.setdefault("id", f"testrun-{uuid.uuid4().hex[:8]}")
        run.setdefault("created_at", datetime.now().isoformat(timespec="seconds"))

        state = _load_json_fallback()
        runs = [r for r in state.get("runs", []) if r.get("id") != run["id"]]
        runs.insert(0, run)
        state["runs"] = runs[:50]
        _save_json_fallback(state)

        if pg_db.init_db():
            try:
                sql = (
                    "INSERT INTO api_test_runs (id, swagger_url, base_url, status, data, created_at) "
                    f"VALUES ({pg_db.sql_b64_text(run['id'])}, {pg_db.sql_b64_text(run.get('swagger_url', ''))}, "
                    f"{pg_db.sql_b64_text(run.get('base_url', ''))}, {pg_db.sql_b64_text(run.get('status', 'COMPLETED'))}, "
                    f"{pg_db.sql_b64_json(run)}, {pg_db.sql_b64_text(run.get('created_at', ''))}) "
                    "ON CONFLICT (id) DO UPDATE SET "
                    "swagger_url = EXCLUDED.swagger_url, base_url = EXCLUDED.base_url, "
                    "status = EXCLUDED.status, data = EXCLUDED.data;"
                )
                pg_db.run_psql(sql, expect_json=False)
            except Exception:
                pass
        return run


def delete_test_run(run_id: str) -> bool:
    with _LOCK:
        state = _load_json_fallback()
        before = len(state.get("runs", []))
        state["runs"] = [r for r in state.get("runs", []) if r.get("id") != run_id]
        removed_local = len(state["runs"]) < before
        if removed_local:
            _save_json_fallback(state)

        removed_pg = False
        if pg_db.init_db():
            try:
                res = pg_db.run_psql(
                    f"WITH del AS (DELETE FROM api_test_runs WHERE id = {pg_db.sql_b64_text(run_id)} RETURNING id) SELECT count(*) FROM del;",
                    expect_json=False,
                )
                removed_pg = str(res).strip().isdigit() and int(str(res).strip()) > 0
            except Exception:
                pass
        return removed_local or removed_pg
