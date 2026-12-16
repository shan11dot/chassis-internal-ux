"""
PostgreSQL Persistence Layer for Chassis Internal Portal.
Reads DATABASE_URL / POSTGRES_URL from `.env` and interacts with PostgreSQL
using psycopg (if installed) or the system `psql` CLI with base64-safe literals.
"""
import base64
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent
ENV_FILE = ROOT_DIR / ".env"
_DB_LOCK = threading.RLock()
_SCHEMA_READY = False


def load_env_file() -> None:
    if not ENV_FILE.exists():
        return
    for raw in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env_file()


def get_database_url() -> str:
    return (
        os.getenv("DATABASE_URL")
        or os.getenv("POSTGRES_URL")
        or "postgresql://athravapatil@127.0.0.1:5432/chassis_internal"
    )


def _find_psql() -> Optional[str]:
    for candidate in (
        shutil.which("psql"),
        "/opt/homebrew/opt/postgresql@16/bin/psql",
        "/opt/homebrew/bin/psql",
        "/usr/local/bin/psql",
    ):
        if candidate and os.path.exists(candidate):
            return candidate
    return None


def sql_b64_text(value: Optional[str]) -> str:
    """Encode arbitrary string safely into a PostgreSQL UTF-8 expression via base64."""
    if value is None:
        return "''"
    b64 = base64.b64encode(str(value).encode("utf-8")).decode("ascii")
    return f"convert_from(decode('{b64}', 'base64'), 'UTF8')"


def sql_b64_json(value: Any) -> str:
    """Encode arbitrary JSON-serializable object safely into PostgreSQL JSONB."""
    raw = json.dumps(value, default=str)
    b64 = base64.b64encode(raw.encode("utf-8")).decode("ascii")
    return f"convert_from(decode('{b64}', 'base64'), 'UTF8')::jsonb"


def run_psql(sql: str, expect_json: bool = False) -> Any:
    """Execute SQL against DATABASE_URL via psql. Returns parsed JSON if expect_json=True."""
    psql_bin = _find_psql()
    if not psql_bin:
        raise RuntimeError("psql binary not found.")

    db_url = get_database_url()
    cmd = [psql_bin, db_url, "-v", "ON_ERROR_STOP=1", "-q", "-t", "-A"]
    res = subprocess.run(cmd, input=sql, capture_output=True, text=True, timeout=15)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or res.stdout.strip() or "psql error")
    out = res.stdout.strip()
    if expect_json:
        return json.loads(out) if out else []
    return out


def init_db(force: bool = False) -> bool:
    """Create PostgreSQL schema in chassis_internal if reachable. Returns True if connected."""
    global _SCHEMA_READY
    with _DB_LOCK:
        if _SCHEMA_READY and not force:
            return True
        schema_sql = """
        CREATE TABLE IF NOT EXISTS doc_projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT DEFAULT '',
            repo_name TEXT DEFAULT '',
            start_date TEXT DEFAULT '',
            target_end_date TEXT DEFAULT '',
            phase TEXT DEFAULT 'kickoff',
            tech_stack TEXT DEFAULT '',
            merged_context TEXT DEFAULT '',
            ai_suggestions JSONB DEFAULT '[]'::jsonb,
            style_profile JSONB DEFAULT '{}'::jsonb,
            scope_filename TEXT DEFAULT '',
            scope_text TEXT DEFAULT '',
            developers JSONB DEFAULT '[]'::jsonb,
            tasks JSONB DEFAULT '[]'::jsonb,
            created_at TEXT DEFAULT '',
            updated_at TEXT DEFAULT ''
        );
        ALTER TABLE doc_projects ADD COLUMN IF NOT EXISTS style_profile JSONB DEFAULT '{}'::jsonb;
        ALTER TABLE doc_projects ADD COLUMN IF NOT EXISTS scope_filename TEXT DEFAULT '';
        ALTER TABLE doc_projects ADD COLUMN IF NOT EXISTS scope_text TEXT DEFAULT '';
        ALTER TABLE doc_projects ADD COLUMN IF NOT EXISTS developers JSONB DEFAULT '[]'::jsonb;
        ALTER TABLE doc_projects ADD COLUMN IF NOT EXISTS tasks JSONB DEFAULT '[]'::jsonb;

        CREATE TABLE IF NOT EXISTS doc_project_developers (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES doc_projects(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            role TEXT DEFAULT '',
            skills TEXT DEFAULT '',
            capacity TEXT DEFAULT '',
            created_at TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS doc_project_tasks (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES doc_projects(id) ON DELETE CASCADE,
            task_key TEXT DEFAULT '',
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            phase TEXT DEFAULT 'build',
            week_number INTEGER DEFAULT 1,
            start_date TEXT DEFAULT '',
            due_date TEXT DEFAULT '',
            assigned_to TEXT DEFAULT '',
            assigned_role TEXT DEFAULT '',
            required_skills TEXT DEFAULT '',
            priority TEXT DEFAULT 'MEDIUM',
            status TEXT DEFAULT 'TODO',
            estimated_hours INTEGER DEFAULT 8,
            updated_at TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS doc_context_entries (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES doc_projects(id) ON DELETE CASCADE,
            source TEXT DEFAULT '',
            doc_type TEXT DEFAULT 'context',
            content TEXT DEFAULT '',
            added_at TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS doc_documents (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES doc_projects(id) ON DELETE CASCADE,
            project_name TEXT DEFAULT '',
            doc_type TEXT NOT NULL,
            doc_label TEXT DEFAULT '',
            title TEXT NOT NULL,
            week_number INTEGER DEFAULT 1,
            phase TEXT DEFAULT 'kickoff',
            source_tool TEXT DEFAULT '',
            filename TEXT DEFAULT '',
            file_path TEXT DEFAULT '',
            content TEXT DEFAULT '',
            created_at TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS github_auth (
            id TEXT PRIMARY KEY,
            data JSONB NOT NULL,
            updated_at TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS github_repos (
            id TEXT PRIMARY KEY,
            full_name TEXT UNIQUE NOT NULL,
            data JSONB NOT NULL,
            updated_at TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS vm_connections (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            data JSONB NOT NULL,
            updated_at TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS cicd_runs (
            id TEXT PRIMARY KEY,
            repo_id TEXT DEFAULT '',
            vm_id TEXT DEFAULT '',
            data JSONB NOT NULL,
            created_at TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS deployment_records (
            project TEXT PRIMARY KEY,
            environment TEXT DEFAULT 'dev',
            vps TEXT DEFAULT '',
            host_port INTEGER,
            hostname TEXT DEFAULT '',
            last_good_tag TEXT DEFAULT '',
            data JSONB NOT NULL,
            updated_at TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS api_test_runs (
            id TEXT PRIMARY KEY,
            swagger_url TEXT DEFAULT '',
            base_url TEXT DEFAULT '',
            status TEXT DEFAULT 'COMPLETED',
            data JSONB NOT NULL,
            created_at TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS master_github_sources (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            full_name TEXT NOT NULL,
            branch TEXT DEFAULT 'main',
            manifest_path TEXT DEFAULT '',
            data JSONB NOT NULL,
            updated_at TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS master_agent_plans (
            id TEXT PRIMARY KEY,
            title TEXT DEFAULT '',
            data JSONB NOT NULL,
            created_at TEXT DEFAULT ''
        );
        """
        try:
            run_psql(schema_sql, expect_json=False)
            _SCHEMA_READY = True
            return True
        except Exception:
            return False


def is_db_connected() -> bool:
    try:
        init_db()
        run_psql("SELECT 1;", expect_json=False)
        return True
    except Exception:
        return False
