"""
Thread-safe PostgreSQL + JSON persistence for project-doc-helper.
Stores tracked projects, timeline metadata, AI suggestions, accumulated context entries,
and generated Architecture / Technical / Weekly Report documents in PostgreSQL (`chassis_internal`)
with automatic local JSON fallback.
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

DOC_HELPER_DIR = Path(__file__).resolve().parent
ROOT_DIR = DOC_HELPER_DIR.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import db as pg_db  # noqa: E402

DATA_DIR = DOC_HELPER_DIR / "data"
DOCS_DIR = DATA_DIR / "docs"
TEMPLATES_DIR = DATA_DIR / "templates"
SCOPES_DIR = DATA_DIR / "scopes"
STATE_FILE = DATA_DIR / "projects_state.json"
_LOCK = threading.RLock()


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
    SCOPES_DIR.mkdir(parents=True, exist_ok=True)


def _default_state() -> Dict[str, Any]:
    return {
        "projects": [],
        "documents": [],
    }


def _load_json_fallback() -> Dict[str, Any]:
    ensure_dirs()
    if not STATE_FILE.exists():
        return _default_state()
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        base = _default_state()
        for k in base:
            if k not in data:
                data[k] = base[k]
        return data
    except Exception:
        return _default_state()


def _save_json_fallback(state: Dict[str, Any]) -> None:
    ensure_dirs()
    fd, tmp_name = tempfile.mkstemp(dir=str(DATA_DIR), prefix="projdocs_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
        os.replace(tmp_name, STATE_FILE)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def _sync_state_to_pg(state: Dict[str, Any]) -> None:
    """Persist full project-doc-helper state to PostgreSQL idempotently."""
    if not pg_db.init_db():
        return

    projects = state.get("projects", [])
    documents = state.get("documents", [])

    stmts: List[str] = ["BEGIN;"]
    proj_ids = [p["id"] for p in projects if p.get("id")]
    if proj_ids:
        in_clause = ", ".join(pg_db.sql_b64_text(pid) for pid in proj_ids)
        stmts.append(f"DELETE FROM doc_projects WHERE id NOT IN ({in_clause});")
    else:
        stmts.append("DELETE FROM doc_projects;")

    for p in projects:
        stmts.append(
            f"""
            INSERT INTO doc_projects (
                id, name, description, repo_name, start_date, target_end_date,
                phase, tech_stack, merged_context, ai_suggestions, style_profile,
                scope_filename, scope_text, developers, tasks, created_at, updated_at
            ) VALUES (
                {pg_db.sql_b64_text(p['id'])},
                {pg_db.sql_b64_text(p.get('name', ''))},
                {pg_db.sql_b64_text(p.get('description', ''))},
                {pg_db.sql_b64_text(p.get('repo_name', ''))},
                {pg_db.sql_b64_text(p.get('start_date', ''))},
                {pg_db.sql_b64_text(p.get('target_end_date', ''))},
                {pg_db.sql_b64_text(p.get('phase', 'kickoff'))},
                {pg_db.sql_b64_text(p.get('tech_stack', ''))},
                {pg_db.sql_b64_text(p.get('merged_context', ''))},
                {pg_db.sql_b64_json(p.get('ai_suggestions', []))},
                {pg_db.sql_b64_json(p.get('style_profile', {}))},
                {pg_db.sql_b64_text(p.get('scope_filename', ''))},
                {pg_db.sql_b64_text(p.get('scope_text', ''))},
                {pg_db.sql_b64_json(p.get('developers', []))},
                {pg_db.sql_b64_json(p.get('tasks', []))},
                {pg_db.sql_b64_text(p.get('created_at', ''))},
                {pg_db.sql_b64_text(p.get('updated_at', ''))}
            )
            ON CONFLICT (id) DO UPDATE SET
                name = EXCLUDED.name,
                description = EXCLUDED.description,
                repo_name = EXCLUDED.repo_name,
                start_date = EXCLUDED.start_date,
                target_end_date = EXCLUDED.target_end_date,
                phase = EXCLUDED.phase,
                tech_stack = EXCLUDED.tech_stack,
                merged_context = EXCLUDED.merged_context,
                ai_suggestions = EXCLUDED.ai_suggestions,
                style_profile = EXCLUDED.style_profile,
                scope_filename = EXCLUDED.scope_filename,
                scope_text = EXCLUDED.scope_text,
                developers = EXCLUDED.developers,
                tasks = EXCLUDED.tasks,
                updated_at = EXCLUDED.updated_at;
            """
        )
        stmts.append(f"DELETE FROM doc_context_entries WHERE project_id = {pg_db.sql_b64_text(p['id'])};")
        for c in p.get("context_entries", []):
            stmts.append(
                f"""
                INSERT INTO doc_context_entries (id, project_id, source, doc_type, content, added_at)
                VALUES (
                    {pg_db.sql_b64_text(c.get('id', new_id('ctx')))},
                    {pg_db.sql_b64_text(p['id'])},
                    {pg_db.sql_b64_text(c.get('source', ''))},
                    {pg_db.sql_b64_text(c.get('doc_type', 'context'))},
                    {pg_db.sql_b64_text(c.get('content', ''))},
                    {pg_db.sql_b64_text(c.get('added_at', ''))}
                );
                """
            )
        stmts.append(f"DELETE FROM doc_project_developers WHERE project_id = {pg_db.sql_b64_text(p['id'])};")
        for dev in p.get("developers", []):
            stmts.append(
                f"""
                INSERT INTO doc_project_developers (id, project_id, name, role, skills, capacity, created_at)
                VALUES (
                    {pg_db.sql_b64_text(dev.get('id', new_id('dev')))},
                    {pg_db.sql_b64_text(p['id'])},
                    {pg_db.sql_b64_text(dev.get('name', ''))},
                    {pg_db.sql_b64_text(dev.get('role', ''))},
                    {pg_db.sql_b64_text(dev.get('skills', ''))},
                    {pg_db.sql_b64_text(dev.get('capacity', ''))},
                    {pg_db.sql_b64_text(dev.get('created_at', now_iso()))}
                );
                """
            )
        stmts.append(f"DELETE FROM doc_project_tasks WHERE project_id = {pg_db.sql_b64_text(p['id'])};")
        for tk in p.get("tasks", []):
            stmts.append(
                f"""
                INSERT INTO doc_project_tasks (
                    id, project_id, task_key, title, description, phase, week_number,
                    start_date, due_date, assigned_to, assigned_role, required_skills,
                    priority, status, estimated_hours, updated_at
                ) VALUES (
                    {pg_db.sql_b64_text(tk.get('id', new_id('task')))},
                    {pg_db.sql_b64_text(p['id'])},
                    {pg_db.sql_b64_text(tk.get('task_key', ''))},
                    {pg_db.sql_b64_text(tk.get('title', ''))},
                    {pg_db.sql_b64_text(tk.get('description', ''))},
                    {pg_db.sql_b64_text(tk.get('phase', 'build'))},
                    {int(tk.get('week_number') or 1)},
                    {pg_db.sql_b64_text(tk.get('start_date', ''))},
                    {pg_db.sql_b64_text(tk.get('due_date', ''))},
                    {pg_db.sql_b64_text(tk.get('assigned_to', ''))},
                    {pg_db.sql_b64_text(tk.get('assigned_role', ''))},
                    {pg_db.sql_b64_text(tk.get('required_skills', ''))},
                    {pg_db.sql_b64_text(tk.get('priority', 'MEDIUM'))},
                    {pg_db.sql_b64_text(tk.get('status', 'TODO'))},
                    {int(tk.get('estimated_hours') or 8)},
                    {pg_db.sql_b64_text(tk.get('updated_at', now_iso()))}
                );
                """
            )

    doc_ids = [d["id"] for d in documents if d.get("id")]
    if doc_ids:
        in_docs = ", ".join(pg_db.sql_b64_text(did) for did in doc_ids)
        stmts.append(f"DELETE FROM doc_documents WHERE id NOT IN ({in_docs});")
    else:
        stmts.append("DELETE FROM doc_documents;")

    for d in documents:
        stmts.append(
            f"""
            INSERT INTO doc_documents (
                id, project_id, project_name, doc_type, doc_label, title,
                week_number, phase, source_tool, filename, file_path, content, created_at
            ) VALUES (
                {pg_db.sql_b64_text(d['id'])},
                {pg_db.sql_b64_text(d.get('project_id', ''))},
                {pg_db.sql_b64_text(d.get('project_name', ''))},
                {pg_db.sql_b64_text(d.get('doc_type', 'arch'))},
                {pg_db.sql_b64_text(d.get('doc_label', ''))},
                {pg_db.sql_b64_text(d.get('title', ''))},
                {int(d.get('week_number') or 1)},
                {pg_db.sql_b64_text(d.get('phase', 'kickoff'))},
                {pg_db.sql_b64_text(d.get('source_tool', ''))},
                {pg_db.sql_b64_text(d.get('filename', ''))},
                {pg_db.sql_b64_text(d.get('file_path', ''))},
                {pg_db.sql_b64_text(d.get('content', ''))},
                {pg_db.sql_b64_text(d.get('created_at', ''))}
            )
            ON CONFLICT (id) DO UPDATE SET
                title = EXCLUDED.title,
                content = EXCLUDED.content,
                doc_label = EXCLUDED.doc_label,
                week_number = EXCLUDED.week_number,
                phase = EXCLUDED.phase;
            """
        )

    stmts.append("COMMIT;")
    pg_db.run_psql("\n".join(stmts), expect_json=False)


def _load_state_from_pg() -> Optional[Dict[str, Any]]:
    if not pg_db.init_db():
        return None
    try:
        proj_rows = pg_db.run_psql(
            "SELECT COALESCE(json_agg(t ORDER BY t.updated_at DESC), '[]'::json) FROM doc_projects t;",
            expect_json=True,
        )
        ctx_rows = pg_db.run_psql(
            "SELECT COALESCE(json_agg(c ORDER BY c.added_at ASC), '[]'::json) FROM doc_context_entries c;",
            expect_json=True,
        )
        doc_rows = pg_db.run_psql(
            "SELECT COALESCE(json_agg(d ORDER BY d.created_at DESC), '[]'::json) FROM doc_documents d;",
            expect_json=True,
        )

        ctx_by_proj: Dict[str, List[Dict[str, Any]]] = {}
        for c in ctx_rows or []:
            ctx_by_proj.setdefault(c.get("project_id", ""), []).append(c)

        projects: List[Dict[str, Any]] = []
        for p in proj_rows or []:
            p["context_entries"] = ctx_by_proj.get(p["id"], [])
            if not isinstance(p.get("ai_suggestions"), list):
                p["ai_suggestions"] = []
            if not isinstance(p.get("style_profile"), dict):
                p["style_profile"] = {}
            if not isinstance(p.get("developers"), list):
                p["developers"] = []
            if not isinstance(p.get("tasks"), list):
                p["tasks"] = []
            p.setdefault("scope_filename", "")
            p.setdefault("scope_text", "")
            projects.append(p)

        return {"projects": projects, "documents": doc_rows or []}
    except Exception:
        return None


def load_doc_state() -> Dict[str, Any]:
    with _LOCK:
        ensure_dirs()
        pg_state = _load_state_from_pg()
        if pg_state is not None:
            # One-time migration if PG is empty but JSON has projects
            if not pg_state["projects"] and STATE_FILE.exists():
                local = _load_json_fallback()
                if local.get("projects"):
                    _sync_state_to_pg(local)
                    return local
            _save_json_fallback(pg_state)
            return pg_state

        state = _load_json_fallback()
        if not STATE_FILE.exists():
            _save_json_fallback(state)
        return state


def save_doc_state(state: Dict[str, Any]) -> None:
    with _LOCK:
        _save_json_fallback(state)
        try:
            _sync_state_to_pg(state)
        except Exception:
            pass


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def sanitize_slug(value: str, fallback: str = "doc") -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", value.strip().lower()).strip("-")
    return slug or fallback


def find_project(state: Dict[str, Any], project_id: str) -> Optional[Dict[str, Any]]:
    for p in state.get("projects", []):
        if p.get("id") == project_id or p.get("name") == project_id:
            return p
    return None


def find_document(state: Dict[str, Any], doc_id: str) -> Optional[Dict[str, Any]]:
    for d in state.get("documents", []):
        if d.get("id") == doc_id:
            return d
    return None


def create_or_update_project(payload: Dict[str, Any], project_id: Optional[str] = None) -> Dict[str, Any]:
    with _LOCK:
        state = load_doc_state()
        existing = find_project(state, project_id) if project_id else None

        name = (payload.get("name") or (existing.get("name") if existing else "")).strip()
        if not name:
            raise ValueError("Project name is required.")

        description = (payload.get("description") if "description" in payload else (existing.get("description", "") if existing else "")).strip()
        repo_name = (payload.get("repo_name") if "repo_name" in payload else (existing.get("repo_name", "") if existing else "")).strip()
        start_date = (payload.get("start_date") if "start_date" in payload else (existing.get("start_date", today_str()) if existing else today_str())).strip() or today_str()
        target_end_date = (payload.get("target_end_date") if "target_end_date" in payload else (existing.get("target_end_date", "") if existing else "")).strip()
        phase = (payload.get("phase") if "phase" in payload else (existing.get("phase", "kickoff") if existing else "kickoff")).strip() or "kickoff"
        tech_stack = (payload.get("tech_stack") if "tech_stack" in payload else (existing.get("tech_stack", "") if existing else "")).strip()

        initial_context = (payload.get("initial_context") or "").strip()
        context_entries: List[Dict[str, Any]] = list(existing.get("context_entries", [])) if existing else []
        merged_context = existing.get("merged_context", "") if existing else ""
        ai_suggestions = existing.get("ai_suggestions", []) if existing else []
        style_profile = existing.get("style_profile", {}) if existing else {}
        scope_filename = existing.get("scope_filename", "") if existing else ""
        scope_text = existing.get("scope_text", "") if existing else ""
        developers = existing.get("developers", []) if existing else []
        tasks = existing.get("tasks", []) if existing else []

        if initial_context:
            context_entries.append({
                "id": new_id("ctx"),
                "source": "initial_setup",
                "doc_type": "context",
                "content": initial_context,
                "added_at": now_iso(),
            })
            merged_context = (merged_context + "\n\n" + initial_context).strip() if merged_context else initial_context

        record = {
            "id": existing["id"] if existing else new_id("proj"),
            "name": name,
            "description": description,
            "repo_name": repo_name,
            "start_date": start_date,
            "target_end_date": target_end_date,
            "phase": phase,
            "tech_stack": tech_stack,
            "merged_context": merged_context,
            "context_entries": context_entries,
            "ai_suggestions": ai_suggestions,
            "style_profile": style_profile,
            "scope_filename": scope_filename,
            "scope_text": scope_text,
            "developers": developers,
            "tasks": tasks,
            "created_at": existing.get("created_at", now_iso()) if existing else now_iso(),
            "updated_at": now_iso(),
        }

        if existing:
            state["projects"] = [record if p["id"] == existing["id"] else p for p in state["projects"]]
        else:
            state["projects"].insert(0, record)

        save_doc_state(state)
        return record


def save_project_ai_suggestions(project_id: str, suggestions: List[Dict[str, Any]]) -> Dict[str, Any]:
    with _LOCK:
        state = load_doc_state()
        project = find_project(state, project_id)
        if not project:
            raise ValueError(f"Project '{project_id}' not found.")
        project["ai_suggestions"] = suggestions
        project["updated_at"] = now_iso()
        save_doc_state(state)
        return project


def save_project_reference_template(
    project_id: str,
    docx_bytes: bytes,
    filename: str,
    style_profile: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Save the uploaded reference `.docx` and its extracted `style_profile.json`
    under `project-doc-helper/data/templates/<project_id>/` and persist to DB.
    """
    with _LOCK:
        ensure_dirs()
        state = load_doc_state()
        project = find_project(state, project_id)
        if not project:
            raise ValueError(f"Project '{project_id}' not found.")

        tpl_dir = TEMPLATES_DIR / project["id"]
        tpl_dir.mkdir(parents=True, exist_ok=True)

        ref_path = tpl_dir / "reference.docx"
        ref_path.write_bytes(docx_bytes)

        profile_with_paths = {
            **style_profile,
            "source_filename": filename,
            "reference_docx_path": str(ref_path),
            "style_json_path": str(tpl_dir / "style_profile.json"),
            "updated_at": now_iso(),
        }

        json_path = tpl_dir / "style_profile.json"
        json_path.write_text(json.dumps(profile_with_paths, indent=2), encoding="utf-8")

        project["style_profile"] = profile_with_paths
        project["updated_at"] = now_iso()
        save_doc_state(state)
        return project


def get_project_style_profile(project: Dict[str, Any]) -> Dict[str, Any]:
    """Load `style_profile.json` from disk if present, otherwise return project's stored style_profile."""
    pid = project.get("id", "")
    if pid:
        json_path = TEMPLATES_DIR / pid / "style_profile.json"
        if json_path.exists():
            try:
                data = json.loads(json_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
    sp = project.get("style_profile")
    return sp if isinstance(sp, dict) else {}


def delete_project(project_id: str) -> bool:
    with _LOCK:
        state = load_doc_state()
        before = len(state["projects"])
        state["projects"] = [p for p in state["projects"] if p["id"] != project_id]
        if len(state["projects"]) == before:
            return False
        state["documents"] = [d for d in state["documents"] if d.get("project_id") != project_id]
        save_doc_state(state)
        return True


def save_project_scope_file(
    project_id: str,
    file_bytes: bytes,
    filename: str,
    scope_text: str,
    append_to_context: bool = True,
) -> Dict[str, Any]:
    """Persist uploaded scope PDF/DOCX and extracted scope text for the project."""
    with _LOCK:
        ensure_dirs()
        state = load_doc_state()
        project = find_project(state, project_id)
        if not project:
            raise ValueError(f"Project '{project_id}' not found.")

        scope_dir = SCOPES_DIR / project["id"]
        scope_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(filename).name or "scope.pdf"
        (scope_dir / safe_name).write_bytes(file_bytes)

        project["scope_filename"] = safe_name
        project["scope_text"] = scope_text.strip()

        if append_to_context and scope_text.strip():
            entries = list(project.get("context_entries", []))
            entries.append({
                "id": new_id("ctx"),
                "source": f"scope_file:{safe_name}",
                "doc_type": "scope",
                "content": scope_text.strip()[:8000],
                "added_at": now_iso(),
            })
            project["context_entries"] = entries
            header = f"### Project Scope ({safe_name} @ {now_iso()})"
            prev = (project.get("merged_context") or "").strip()
            excerpt = scope_text.strip()[:6000]
            project["merged_context"] = f"{prev}\n\n{header}\n{excerpt}" if prev else f"{header}\n{excerpt}"

        project["updated_at"] = now_iso()
        save_doc_state(state)
        return project


def _norm_csv_text(val: Any) -> str:
    if isinstance(val, list):
        return ", ".join(str(x).strip() for x in val if str(x).strip())
    return str(val or "").strip()


def add_or_update_developer(
    project_id: str,
    payload: Dict[str, Any],
    dev_id: Optional[str] = None,
) -> Dict[str, Any]:
    with _LOCK:
        state = load_doc_state()
        project = find_project(state, project_id)
        if not project:
            raise ValueError(f"Project '{project_id}' not found.")

        devs: List[Dict[str, Any]] = list(project.get("developers", []))
        existing = next((d for d in devs if d.get("id") == dev_id), None) if dev_id else None

        name = (payload.get("name") if "name" in payload else (existing.get("name", "") if existing else "")).strip()
        if not name:
            raise ValueError("Developer name is required.")

        raw_role = payload.get("role") if "role" in payload else (existing.get("role", "Developer") if existing else "Developer")
        raw_skills = payload.get("skills") if "skills" in payload else (existing.get("skills", "") if existing else "")
        if "capacity" in payload:
            raw_cap = payload.get("capacity")
        elif "capacity_hours" in payload and payload.get("capacity_hours") is not None:
            raw_cap = f"{payload.get('capacity_hours')} hrs/wk"
        else:
            raw_cap = existing.get("capacity", "40 hrs/wk") if existing else "40 hrs/wk"

        record = {
            "id": existing["id"] if existing else new_id("dev"),
            "name": name,
            "role": str(raw_role or "Developer").strip(),
            "skills": _norm_csv_text(raw_skills),
            "capacity": str(raw_cap or "40 hrs/wk").strip(),
            "created_at": existing.get("created_at", now_iso()) if existing else now_iso(),
        }
        if existing:
            devs = [record if d.get("id") == existing["id"] else d for d in devs]
        else:
            devs.append(record)

        project["developers"] = devs
        project["updated_at"] = now_iso()
        save_doc_state(state)
        return record


def delete_developer(project_id: str, dev_id: str) -> bool:
    with _LOCK:
        state = load_doc_state()
        project = find_project(state, project_id)
        if not project:
            raise ValueError(f"Project '{project_id}' not found.")
        devs = list(project.get("developers", []))
        filtered = [d for d in devs if d.get("id") != dev_id]
        if len(filtered) == len(devs):
            return False
        project["developers"] = filtered
        project["updated_at"] = now_iso()
        save_doc_state(state)
        return True


def replace_project_tasks(project_id: str, tasks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    with _LOCK:
        state = load_doc_state()
        project = find_project(state, project_id)
        if not project:
            raise ValueError(f"Project '{project_id}' not found.")
        project["tasks"] = tasks
        project["updated_at"] = now_iso()
        save_doc_state(state)
        return tasks


def add_or_update_task(
    project_id: str,
    payload: Dict[str, Any],
    task_id: Optional[str] = None,
) -> Dict[str, Any]:
    with _LOCK:
        state = load_doc_state()
        project = find_project(state, project_id)
        if not project:
            raise ValueError(f"Project '{project_id}' not found.")

        tasks: List[Dict[str, Any]] = list(project.get("tasks", []))
        existing = next((t for t in tasks if t.get("id") == task_id), None) if task_id else None

        title = (payload.get("title") if "title" in payload else (existing.get("title", "") if existing else "")).strip()
        if not title:
            raise ValueError("Task title is required.")

        assigned_to = str(payload.get("assigned_to") if "assigned_to" in payload else (existing.get("assigned_to", "") if existing else "")).strip()
        assigned_role = str(payload.get("assigned_role") if "assigned_role" in payload else (existing.get("assigned_role", "") if existing else "")).strip()
        if not assigned_to and payload.get("assigned_dev_id"):
            matched_dev = next((d for d in project.get("developers", []) if d.get("id") == payload.get("assigned_dev_id")), None)
            if matched_dev:
                assigned_to = matched_dev.get("name", "")
                assigned_role = assigned_role or matched_dev.get("role", "")
        elif assigned_to and not assigned_role:
            matched_dev = next((d for d in project.get("developers", []) if d.get("name", "").lower() == assigned_to.lower()), None)
            if matched_dev:
                assigned_role = matched_dev.get("role", "")

        req_skills_raw = payload.get("required_skills") if "required_skills" in payload else (existing.get("required_skills", "") if existing else "")

        next_num = len(tasks) + 1
        record = {
            "id": existing["id"] if existing else new_id("task"),
            "task_key": str(payload.get("task_key") if "task_key" in payload else (existing.get("task_key", f"TASK-{next_num:02d}") if existing else f"TASK-{next_num:02d}")).strip(),
            "title": title,
            "description": str(payload.get("description") if "description" in payload else (existing.get("description", "") if existing else "")).strip(),
            "phase": str(payload.get("phase") if "phase" in payload else (existing.get("phase", "build") if existing else "build")).strip(),
            "week_number": int(payload.get("week_number") if "week_number" in payload and payload.get("week_number") is not None else (existing.get("week_number", 1) if existing else 1)),
            "start_date": str(payload.get("start_date") if "start_date" in payload else (existing.get("start_date", project.get("start_date", today_str())) if existing else project.get("start_date", today_str()))).strip(),
            "due_date": str(payload.get("due_date") if "due_date" in payload else (existing.get("due_date", "") if existing else "")).strip(),
            "assigned_to": assigned_to,
            "assigned_role": assigned_role,
            "required_skills": _norm_csv_text(req_skills_raw),
            "priority": str(payload.get("priority") if "priority" in payload else (existing.get("priority", "MEDIUM") if existing else "MEDIUM")).strip().upper(),
            "status": str(payload.get("status") if "status" in payload else (existing.get("status", "TODO") if existing else "TODO")).strip().upper(),
            "estimated_hours": int(payload.get("estimated_hours") if "estimated_hours" in payload and payload.get("estimated_hours") is not None else (existing.get("estimated_hours", 8) if existing else 8)),
            "updated_at": now_iso(),
        }

        if existing:
            tasks = [record if t.get("id") == existing["id"] else t for t in tasks]
        else:
            tasks.append(record)

        project["tasks"] = tasks
        project["updated_at"] = now_iso()
        save_doc_state(state)
        return record


def delete_task(project_id: str, task_id: str) -> bool:
    with _LOCK:
        state = load_doc_state()
        project = find_project(state, project_id)
        if not project:
            raise ValueError(f"Project '{project_id}' not found.")
        tasks = list(project.get("tasks", []))
        filtered = [t for t in tasks if t.get("id") != task_id]
        if len(filtered) == len(tasks):
            return False
        project["tasks"] = filtered
        project["updated_at"] = now_iso()
        save_doc_state(state)
        return True
