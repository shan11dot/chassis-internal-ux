"""
Persistent JSON storage and secret file management for github-helper.
"""
import json
import os
import re
import sys
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

HELPER_DIR = Path(__file__).resolve().parent
ROOT_DIR = HELPER_DIR.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import db as pg_db  # noqa: E402

DATA_DIR = HELPER_DIR / "data"
KEYS_DIR = DATA_DIR / "keys"
WORKSPACES_DIR = DATA_DIR / "workspaces"
STATE_FILE = DATA_DIR / "state.json"
_STATE_LOCK = threading.RLock()


def ensure_data_dirs() -> None:
    """Create data directories with restricted permissions."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    KEYS_DIR.mkdir(parents=True, exist_ok=True)
    WORKSPACES_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(DATA_DIR, 0o700)
        os.chmod(KEYS_DIR, 0o700)
    except OSError:
        pass


def _default_state() -> Dict[str, Any]:
    return {
        "github": {
            "key_label": "",
            "private_key_path": "",
            "public_key": "",
            "fingerprint": "",
            "username": "",
            "pat_token": "",
            "ssh_verified": False,
            "last_tested_at": "",
            "ssh_message": "",
        },
        "repos": [],
        "vms": [],
        "cicd_runs": [],
        "deployment_records": [],
    }


def _sync_github_state_to_pg(state: Dict[str, Any]) -> None:
    if not pg_db.init_db():
        return
    stmts: List[str] = ["BEGIN;"]

    stmts.append(
        f"""
        INSERT INTO github_auth (id, data, updated_at)
        VALUES ('default', {pg_db.sql_b64_json(state.get('github', {}))}, {pg_db.sql_b64_text(now_iso())})
        ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data, updated_at = EXCLUDED.updated_at;
        """
    )

    repos = state.get("repos", [])
    repo_ids = [r["id"] for r in repos if r.get("id")]
    if repo_ids:
        in_r = ", ".join(pg_db.sql_b64_text(rid) for rid in repo_ids)
        stmts.append(f"DELETE FROM github_repos WHERE id NOT IN ({in_r});")
    else:
        stmts.append("DELETE FROM github_repos;")

    for r in repos:
        stmts.append(
            f"""
            INSERT INTO github_repos (id, full_name, data, updated_at)
            VALUES (
                {pg_db.sql_b64_text(r['id'])},
                {pg_db.sql_b64_text(r.get('full_name', ''))},
                {pg_db.sql_b64_json(r)},
                {pg_db.sql_b64_text(r.get('last_checked_at', now_iso()))}
            )
            ON CONFLICT (id) DO UPDATE SET full_name = EXCLUDED.full_name, data = EXCLUDED.data, updated_at = EXCLUDED.updated_at;
            """
        )

    vms = state.get("vms", [])
    vm_ids = [v["id"] for v in vms if v.get("id")]
    if vm_ids:
        in_v = ", ".join(pg_db.sql_b64_text(vid) for vid in vm_ids)
        stmts.append(f"DELETE FROM vm_connections WHERE id NOT IN ({in_v});")
    else:
        stmts.append("DELETE FROM vm_connections;")

    for v in vms:
        stmts.append(
            f"""
            INSERT INTO vm_connections (id, name, data, updated_at)
            VALUES (
                {pg_db.sql_b64_text(v['id'])},
                {pg_db.sql_b64_text(v.get('name', ''))},
                {pg_db.sql_b64_json(v)},
                {pg_db.sql_b64_text(v.get('last_tested_at', now_iso()))}
            )
            ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, data = EXCLUDED.data, updated_at = EXCLUDED.updated_at;
            """
        )

    runs = state.get("cicd_runs", [])
    run_ids = [run["id"] for run in runs if run.get("id")]
    if run_ids:
        in_c = ", ".join(pg_db.sql_b64_text(cid) for cid in run_ids)
        stmts.append(f"DELETE FROM cicd_runs WHERE id NOT IN ({in_c});")
    else:
        stmts.append("DELETE FROM cicd_runs;")

    for run in runs:
        stmts.append(
            f"""
            INSERT INTO cicd_runs (id, repo_id, vm_id, data, created_at)
            VALUES (
                {pg_db.sql_b64_text(run['id'])},
                {pg_db.sql_b64_text(run.get('repo_id', ''))},
                {pg_db.sql_b64_text(run.get('vm_id', ''))},
                {pg_db.sql_b64_json(run)},
                {pg_db.sql_b64_text(run.get('created_at', now_iso()))}
            )
            ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data;
            """
        )

    dep_recs = state.get("deployment_records", [])
    dep_projects = [d["project"] for d in dep_recs if d.get("project")]
    if dep_projects:
        in_d = ", ".join(pg_db.sql_b64_text(dp) for dp in dep_projects)
        stmts.append(f"DELETE FROM deployment_records WHERE project NOT IN ({in_d});")
    else:
        stmts.append("DELETE FROM deployment_records;")

    for rec in dep_recs:
        stmts.append(
            f"""
            INSERT INTO deployment_records (project, environment, vps, host_port, hostname, last_good_tag, data, updated_at)
            VALUES (
                {pg_db.sql_b64_text(rec['project'])},
                {pg_db.sql_b64_text(rec.get('environment', 'dev'))},
                {pg_db.sql_b64_text(rec.get('vps', ''))},
                {int(rec.get('host_port') or 0)},
                {pg_db.sql_b64_text(rec.get('hostname', ''))},
                {pg_db.sql_b64_text(rec.get('last_good_tag', ''))},
                {pg_db.sql_b64_json(rec)},
                {pg_db.sql_b64_text(now_iso())}
            )
            ON CONFLICT (project) DO UPDATE SET
                vps = EXCLUDED.vps,
                host_port = EXCLUDED.host_port,
                hostname = EXCLUDED.hostname,
                last_good_tag = EXCLUDED.last_good_tag,
                data = EXCLUDED.data,
                updated_at = EXCLUDED.updated_at;
            """
        )

    stmts.append("COMMIT;")
    pg_db.run_psql("\n".join(stmts), expect_json=False)


def _load_github_state_from_pg() -> Optional[Dict[str, Any]]:
    if not pg_db.init_db():
        return None
    try:
        auth_rows = pg_db.run_psql("SELECT COALESCE(json_agg(data), '[]'::json) FROM github_auth WHERE id='default';", expect_json=True)
        repo_rows = pg_db.run_psql("SELECT COALESCE(json_agg(data), '[]'::json) FROM github_repos;", expect_json=True)
        vm_rows = pg_db.run_psql("SELECT COALESCE(json_agg(data), '[]'::json) FROM vm_connections;", expect_json=True)
        run_rows = pg_db.run_psql("SELECT COALESCE(json_agg(data ORDER BY created_at DESC), '[]'::json) FROM cicd_runs;", expect_json=True)
        dep_rows = pg_db.run_psql("SELECT COALESCE(json_agg(data ORDER BY updated_at DESC), '[]'::json) FROM deployment_records;", expect_json=True)

        base = _default_state()
        if auth_rows:
            base["github"] = {**base["github"], **auth_rows[0]}
        base["repos"] = repo_rows or []
        base["vms"] = vm_rows or []
        base["cicd_runs"] = run_rows or []
        base["deployment_records"] = dep_rows or []
        return base
    except Exception:
        return None


def _save_json_file(state: Dict[str, Any]) -> None:
    ensure_data_dirs()
    fd, tmp_name = tempfile.mkstemp(dir=str(DATA_DIR), prefix="state_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
        os.replace(tmp_name, STATE_FILE)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
    try:
        os.chmod(STATE_FILE, 0o600)
    except OSError:
        pass


def load_state() -> Dict[str, Any]:
    """Load persisted state safely from PostgreSQL (with local JSON fallback)."""
    with _STATE_LOCK:
        ensure_data_dirs()
        pg_state = _load_github_state_from_pg()
        if pg_state is not None:
            _save_json_file(pg_state)
            return pg_state

        if not STATE_FILE.exists():
            state = _default_state()
            _save_json_file(state)
            return state
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            base = _default_state()
            for key in base:
                if key not in data:
                    data[key] = base[key]
            return data
        except Exception:
            return _default_state()


def save_state(state: Dict[str, Any]) -> None:
    """Persist state to disk and PostgreSQL with restricted file permissions."""
    with _STATE_LOCK:
        _save_json_file(state)
        try:
            _sync_github_state_to_pg(state)
        except Exception:
            pass


def sanitize_slug(value: str, fallback: str = "item") -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", value.strip().lower()).strip("-")
    return slug or fallback


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def public_github_view(gh: Dict[str, Any]) -> Dict[str, Any]:
    """Return a sanitized GitHub auth view without exposing raw private key or PAT."""
    token = gh.get("pat_token") or ""
    masked_pat = f"{token[:4]}...{token[-4:]}" if len(token) > 10 else ("configured" if token else "")
    return {
        "key_label": gh.get("key_label", ""),
        "has_ssh_key": bool(gh.get("private_key_path") and os.path.exists(gh.get("private_key_path", ""))),
        "private_key_path": gh.get("private_key_path", ""),
        "public_key": gh.get("public_key", ""),
        "fingerprint": gh.get("fingerprint", ""),
        "username": gh.get("username", ""),
        "has_pat": bool(token),
        "masked_pat": masked_pat,
        "ssh_verified": bool(gh.get("ssh_verified", False)),
        "last_tested_at": gh.get("last_tested_at", ""),
        "ssh_message": gh.get("ssh_message", ""),
    }


def public_vm_view(vm: Dict[str, Any]) -> Dict[str, Any]:
    """Return sanitized VM metadata without exposing raw SSH private keys or passwords."""
    return {
        "id": vm.get("id"),
        "name": vm.get("name"),
        "host": vm.get("host"),
        "port": vm.get("port", 22),
        "username": vm.get("username"),
        "auth_type": vm.get("auth_type", "ssh_key"),
        "has_ssh_key": bool(vm.get("ssh_key_path") and os.path.exists(vm.get("ssh_key_path", ""))),
        "ssh_key_path": vm.get("ssh_key_path", ""),
        "has_password": bool(vm.get("password")),
        "deploy_path": vm.get("deploy_path", "/opt/apps"),
        "runtime": vm.get("runtime", "auto"),
        "app_port": vm.get("app_port", 8000),
        "status": vm.get("status", "untested"),
        "last_tested_at": vm.get("last_tested_at", ""),
        "system_info": vm.get("system_info", {}),
        "last_error": vm.get("last_error", ""),
        "created_at": vm.get("created_at", ""),
    }


def find_repo(state: Dict[str, Any], repo_id: str) -> Optional[Dict[str, Any]]:
    for repo in state.get("repos", []):
        if repo.get("id") == repo_id or repo.get("full_name") == repo_id:
            return repo
    return None


def find_vm(state: Dict[str, Any], vm_id: str) -> Optional[Dict[str, Any]]:
    for vm in state.get("vms", []):
        if vm.get("id") == vm_id or vm.get("name") == vm_id:
            return vm
    return None
