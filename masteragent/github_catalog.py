"""
GitHub Catalog & Manifest Reader for Master Agent.
Connects to:
  1. One Tools Repository (reads tools.md / tools.json / README.md)
  2. One or more Pre-Built Agent Repositories (reads agent.md / agent_config.json / README.md)

Reads ONLY the manifest (.md or .json) file instead of scanning/cloning all source files,
and stores the structured catalog in PostgreSQL with local JSON fallback.
"""
import base64
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

MASTER_DIR = Path(__file__).resolve().parent
ROOT_DIR = MASTER_DIR.parent
GITHUB_HELPER_DIR = ROOT_DIR / "github-helper"
for p in (str(ROOT_DIR), str(GITHUB_HELPER_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import db as pg_db  # noqa: E402
from llm_client import call_env_llm  # noqa: E402
from repo_manager import normalize_repo_identifier  # noqa: E402
from ssh_manager import get_github_ssh_env  # noqa: E402
from store import load_state as load_gh_state  # noqa: E402

DATA_DIR = MASTER_DIR / "data"
CATALOG_FILE = DATA_DIR / "github_catalog.json"
_LOCK = threading.RLock()

TOOLS_MANIFEST_CANDIDATES = ["tools.md", "TOOLS.md", "tools.json", "manifest.json", "README.md"]
AGENT_MANIFEST_CANDIDATES = ["agent.md", "AGENT.md", "agents.md", "AGENTS.md", "agent_config.json", "agent.json", "manifest.json", "README.md"]


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def _load_fallback() -> Dict[str, Any]:
    _ensure_dirs()
    if not CATALOG_FILE.exists():
        return {"sources": [], "plans": []}
    try:
        data = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
        return {
            "sources": data.get("sources") if isinstance(data.get("sources"), list) else [],
            "plans": data.get("plans") if isinstance(data.get("plans"), list) else [],
        }
    except Exception:
        return {"sources": [], "plans": []}


def _save_fallback(state: Dict[str, Any]) -> None:
    _ensure_dirs()
    fd, tmp = tempfile.mkstemp(dir=str(DATA_DIR), prefix="ghcat_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, default=str)
        os.replace(tmp, CATALOG_FILE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def list_sources() -> List[Dict[str, Any]]:
    with _LOCK:
        if pg_db.init_db():
            try:
                rows = pg_db.run_psql(
                    "SELECT COALESCE(json_agg(data ORDER BY updated_at DESC), '[]'::json) FROM master_github_sources;",
                    expect_json=True,
                )
                if isinstance(rows, list):
                    return rows
            except Exception:
                pass
        return _load_fallback().get("sources", [])


def _save_sources_list(sources: List[Dict[str, Any]]) -> None:
    with _LOCK:
        fb = _load_fallback()
        fb["sources"] = sources
        _save_fallback(fb)

        if pg_db.init_db():
            try:
                stmts = ["BEGIN;"]
                ids = [s["id"] for s in sources if s.get("id")]
                if ids:
                    in_clause = ", ".join(pg_db.sql_b64_text(i) for i in ids)
                    stmts.append(f"DELETE FROM master_github_sources WHERE id NOT IN ({in_clause});")
                else:
                    stmts.append("DELETE FROM master_github_sources;")
                for s in sources:
                    stmts.append(
                        f"""
                        INSERT INTO master_github_sources (id, kind, full_name, branch, manifest_path, data, updated_at)
                        VALUES (
                            {pg_db.sql_b64_text(s['id'])},
                            {pg_db.sql_b64_text(s.get('kind', 'agent_repo'))},
                            {pg_db.sql_b64_text(s.get('full_name', ''))},
                            {pg_db.sql_b64_text(s.get('branch', 'main'))},
                            {pg_db.sql_b64_text(s.get('manifest_path', ''))},
                            {pg_db.sql_b64_json(s)},
                            {pg_db.sql_b64_text(s.get('updated_at', _now_iso()))}
                        )
                        ON CONFLICT (id) DO UPDATE SET
                            kind = EXCLUDED.kind,
                            full_name = EXCLUDED.full_name,
                            branch = EXCLUDED.branch,
                            manifest_path = EXCLUDED.manifest_path,
                            data = EXCLUDED.data,
                            updated_at = EXCLUDED.updated_at;
                        """
                    )
                stmts.append("COMMIT;")
                pg_db.run_psql("\n".join(stmts), expect_json=False)
            except Exception:
                pass


def list_plans() -> List[Dict[str, Any]]:
    with _LOCK:
        if pg_db.init_db():
            try:
                rows = pg_db.run_psql(
                    "SELECT COALESCE(json_agg(data ORDER BY created_at DESC), '[]'::json) FROM master_agent_plans;",
                    expect_json=True,
                )
                if isinstance(rows, list):
                    return rows
            except Exception:
                pass
        return _load_fallback().get("plans", [])


def save_plan(plan: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        rec = dict(plan)
        rec.setdefault("id", f"plan-{uuid.uuid4().hex[:8]}")
        rec.setdefault("created_at", _now_iso())

        fb = _load_fallback()
        plans = [p for p in fb.get("plans", []) if p.get("id") != rec["id"]]
        plans.insert(0, rec)
        fb["plans"] = plans[:50]
        _save_fallback(fb)

        if pg_db.init_db():
            try:
                sql = (
                    "INSERT INTO master_agent_plans (id, title, data, created_at) "
                    f"VALUES ({pg_db.sql_b64_text(rec['id'])}, {pg_db.sql_b64_text(rec.get('title', ''))}, "
                    f"{pg_db.sql_b64_json(rec)}, {pg_db.sql_b64_text(rec['created_at'])}) "
                    "ON CONFLICT (id) DO UPDATE SET title = EXCLUDED.title, data = EXCLUDED.data;"
                )
                pg_db.run_psql(sql, expect_json=False)
            except Exception:
                pass
        return rec


def delete_plan(plan_id: str) -> bool:
    with _LOCK:
        fb = _load_fallback()
        before = len(fb.get("plans", []))
        fb["plans"] = [p for p in fb.get("plans", []) if p.get("id") != plan_id]
        removed = len(fb["plans"]) < before
        if removed:
            _save_fallback(fb)
        if pg_db.init_db():
            try:
                res = pg_db.run_psql(
                    f"WITH del AS (DELETE FROM master_agent_plans WHERE id = {pg_db.sql_b64_text(plan_id)} RETURNING id) SELECT count(*) FROM del;",
                    expect_json=False,
                )
                if str(res).strip().isdigit() and int(str(res).strip()) > 0:
                    removed = True
            except Exception:
                pass
        return removed


def _fetch_single_file_github(full_name: str, branch: str, file_path: str) -> Optional[str]:
    """Fetch a single .md/.json manifest file without cloning the repo."""
    gh = load_gh_state().get("github", {})
    pat = (gh.get("pat_token") or "").strip()
    clean_path = file_path.lstrip("/")
    encoded_path = "/".join(urllib.parse.quote(seg) for seg in clean_path.split("/"))

    # 1. GitHub Contents API (supports private repos when PAT is saved)
    api_url = f"https://api.github.com/repos/{full_name}/contents/{encoded_path}?ref={urllib.parse.quote(branch)}"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ChassisInternal-MasterAgent",
    }
    if pat:
        headers["Authorization"] = f"Bearer {pat}"

    try:
        req = urllib.request.Request(api_url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if isinstance(payload, dict) and payload.get("content"):
            raw_b64 = payload["content"].replace("\n", "")
            return base64.b64decode(raw_b64).decode("utf-8", errors="replace")
    except Exception:
        pass

    # 2. Public raw.githubusercontent.com fallback
    if not pat:
        raw_url = f"https://raw.githubusercontent.com/{full_name}/{urllib.parse.quote(branch)}/{encoded_path}"
        try:
            req = urllib.request.Request(raw_url, headers={"User-Agent": "ChassisInternal-MasterAgent"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception:
            pass

    # 3. SSH single-file fetch via git archive --remote (no full clone)
    if gh.get("private_key_path") and os.path.exists(gh["private_key_path"]):
        ssh_url = f"git@github.com:{full_name}.git"
        try:
            env = get_github_ssh_env()
            proc = subprocess.run(
                ["git", "archive", f"--remote={ssh_url}", branch, clean_path],
                capture_output=True,
                timeout=15,
                env=env,
            )
            if proc.returncode == 0 and proc.stdout:
                with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r:*") as tf:
                    member = tf.getmembers()[0]
                    fobj = tf.extractfile(member)
                    if fobj:
                        return fobj.read().decode("utf-8", errors="replace")
        except Exception:
            pass

    return None


def _resolve_manifest_from_github(
    full_name: str,
    branch: str,
    manifest_path: str,
    kind: str,
) -> Tuple[str, str]:
    candidates: List[str] = []
    if (manifest_path or "").strip() and manifest_path.strip().lower() != "auto":
        candidates.append(manifest_path.strip())
    else:
        candidates = TOOLS_MANIFEST_CANDIDATES if kind == "tools_repo" else AGENT_MANIFEST_CANDIDATES

    for cand in candidates:
        txt = _fetch_single_file_github(full_name, branch, cand)
        if txt is not None and txt.strip():
            return cand, txt

    raise ValueError(
        f"Could not fetch manifest ({', '.join(candidates)}) from '{full_name}' on branch '{branch}'. "
        "Verify the repo name, branch, manifest filename, and GitHub PAT/SSH access (or paste manifest content directly)."
    )


def parse_tools_manifest(raw_text: str, manifest_path: str, full_name: str, branch: str) -> List[Dict[str, Any]]:
    text = (raw_text or "").strip()
    if not text:
        return []

    tools: List[Dict[str, Any]] = []
    # 1. Try JSON
    if manifest_path.lower().endswith(".json") or text.startswith("{") or text.startswith("["):
        try:
            parsed = json.loads(text)
            raw_list = parsed.get("tools", []) if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
            if isinstance(parsed, dict) and not raw_list:
                raw_list = [{"name": k, **(v if isinstance(v, dict) else {"description": str(v)})} for k, v in parsed.items()]
            for item in raw_list:
                if isinstance(item, dict) and item.get("name"):
                    tools.append({
                        "name": str(item["name"]).strip(),
                        "display_name": str(item.get("display_name") or item["name"]).strip(),
                        "category": str(item.get("category") or "github_tool").strip(),
                        "description": str(item.get("description") or "").strip(),
                        "source_repo": full_name,
                        "branch": branch,
                        "manifest_path": manifest_path,
                    })
                elif isinstance(item, str) and item.strip():
                    tools.append({
                        "name": item.strip(),
                        "display_name": item.strip(),
                        "category": "github_tool",
                        "description": "",
                        "source_repo": full_name,
                        "branch": branch,
                        "manifest_path": manifest_path,
                    })
            if tools:
                return tools
        except json.JSONDecodeError:
            pass

    # 2. Markdown table rows: | tool_name | category | description |
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("|") and s.endswith("|"):
            cells = [c.strip().strip("`*") for c in s.strip("|").split("|")]
            if not cells or all(re.match(r"^:?-{2,}:?$", c) for c in cells):
                continue
            if cells[0].lower() in ("tool", "name", "tool name", "identifier", "id"):
                continue
            name = cells[0]
            cat = cells[1] if len(cells) >= 3 else "github_tool"
            desc = cells[2] if len(cells) >= 3 else (cells[1] if len(cells) == 2 else "")
            if name:
                tools.append({
                    "name": name,
                    "display_name": name,
                    "category": cat or "github_tool",
                    "description": desc,
                    "source_repo": full_name,
                    "branch": branch,
                    "manifest_path": manifest_path,
                })

    # 3. Markdown bullets: - `tool_name` (category): description  OR  - **tool_name** - description
    if not tools:
        for line in text.splitlines():
            m = re.match(
                r"^\s*[-*]\s+[`*]*(?P<name>[a-zA-Z0-9_.-]+)[`*]*\s*(?:\((?P<cat>[^)]+)\))?\s*(?:[:\-–—]\s*(?P<desc>.+))?$",
                line,
            )
            if m and m.group("name"):
                nm = m.group("name").strip()
                if nm.lower() in ("note", "example", "usage", "overview", "tools"):
                    continue
                tools.append({
                    "name": nm,
                    "display_name": nm,
                    "category": (m.group("cat") or "github_tool").strip(),
                    "description": (m.group("desc") or "").strip(),
                    "source_repo": full_name,
                    "branch": branch,
                    "manifest_path": manifest_path,
                })

    # 4. LLM extraction fallback for unstructured Markdown
    if not tools:
        llm = call_env_llm(
            prompt=f"Extract the list of tools from this Markdown manifest:\n\n{text[:5000]}",
            system_prompt=(
                "Return strict JSON: {\"tools\": [{\"name\": str, \"display_name\": str, "
                "\"category\": str, \"description\": str}]}"
            ),
            temperature=0.1,
            response_format="json",
            timeout=20,
        )
        if llm.get("ok"):
            try:
                for item in json.loads(llm["content"]).get("tools", []):
                    if isinstance(item, dict) and item.get("name"):
                        tools.append({
                            "name": str(item["name"]).strip(),
                            "display_name": str(item.get("display_name") or item["name"]).strip(),
                            "category": str(item.get("category") or "github_tool").strip(),
                            "description": str(item.get("description") or "").strip(),
                            "source_repo": full_name,
                            "branch": branch,
                            "manifest_path": manifest_path,
                        })
            except Exception:
                pass

    return tools


def parse_agent_manifest(raw_text: str, manifest_path: str, full_name: str, branch: str) -> List[Dict[str, Any]]:
    text = (raw_text or "").strip()
    if not text:
        return []

    agents: List[Dict[str, Any]] = []

    # 1. Try JSON
    if manifest_path.lower().endswith(".json") or text.startswith("{") or text.startswith("["):
        try:
            parsed = json.loads(text)
            raw_list = parsed.get("agents", []) if isinstance(parsed, dict) and isinstance(parsed.get("agents"), list) else (
                parsed if isinstance(parsed, list) else ([parsed] if isinstance(parsed, dict) else [])
            )
            for item in raw_list:
                if not isinstance(item, dict):
                    continue
                nm = item.get("agent_name") or item.get("name") or full_name.split("/")[-1]
                t_used = item.get("tools_used") or item.get("tools") or []
                if isinstance(t_used, str):
                    t_used = [x.strip() for x in t_used.split(",") if x.strip()]
                agents.append({
                    "agent_name": str(nm).strip(),
                    "purpose": str(item.get("description") or item.get("purpose") or "").strip(),
                    "domain": str(item.get("domain") or "general").strip(),
                    "tools_used": [str(t).strip() for t in t_used if str(t).strip()],
                    "structure": str(item.get("routing") or item.get("structure") or "").strip(),
                    "source_repo": full_name,
                    "branch": branch,
                    "manifest_path": manifest_path,
                })
            if agents:
                return agents
        except json.JSONDecodeError:
            pass

    # 2. Markdown parser (supports single-agent agent.md or multi-agent sections)
    # Try LLM first for high-fidelity extraction from arbitrary .md docs
    llm = call_env_llm(
        prompt=f"Extract pre-built agent summary and tools used from this Markdown manifest ({full_name}):\n\n{text[:5000]}",
        system_prompt=(
            "Return strict JSON: {\"agents\": [{\"agent_name\": str, \"purpose\": str, "
            "\"domain\": str, \"tools_used\": [str], \"structure\": str}]}. "
            "Only include tools explicitly mentioned in the manifest."
        ),
        temperature=0.1,
        response_format="json",
        timeout=20,
    )
    if llm.get("ok"):
        try:
            for item in json.loads(llm["content"]).get("agents", []):
                if isinstance(item, dict) and item.get("agent_name"):
                    agents.append({
                        "agent_name": str(item["agent_name"]).strip(),
                        "purpose": str(item.get("purpose") or "").strip(),
                        "domain": str(item.get("domain") or "general").strip(),
                        "tools_used": [str(t).strip() for t in (item.get("tools_used") or []) if str(t).strip()],
                        "structure": str(item.get("structure") or "").strip(),
                        "source_repo": full_name,
                        "branch": branch,
                        "manifest_path": manifest_path,
                    })
            if agents:
                return agents
        except Exception:
            pass

    # Deterministic Markdown fallback
    h1 = re.search(r"^#\s+(.+)$", text, flags=re.MULTILINE)
    agent_name = h1.group(1).strip() if h1 else full_name.split("/")[-1]
    tools_found: List[str] = []
    tools_line = re.search(r"(?:tools(?:\s+used)?|uses\s+tools)\s*[:\-]\s*(.+)", text, flags=re.IGNORECASE)
    if tools_line:
        tools_found = [t.strip(" `*") for t in re.split(r"[,|]", tools_line.group(1)) if t.strip(" `*")]
    if not tools_found:
        in_tools_sec = False
        for line in text.splitlines():
            if re.match(r"^#{1,3}\s+.*tools", line, flags=re.IGNORECASE):
                in_tools_sec = True
                continue
            if in_tools_sec and re.match(r"^#{1,3}\s+", line):
                in_tools_sec = False
            if in_tools_sec:
                m = re.match(r"^\s*[-*]\s+[`*]*([a-zA-Z0-9_.-]+)", line)
                if m:
                    tools_found.append(m.group(1))
    if not tools_found:
        tools_found = list(dict.fromkeys(re.findall(r"`([a-zA-Z0-9_.-]+)`", text)))[:10]

    paras = [p.strip() for p in text.split("\n\n") if p.strip() and not p.strip().startswith("#")]
    purpose = paras[0][:300] if paras else f"Pre-built agent from {full_name}"
    return [{
        "agent_name": agent_name,
        "purpose": purpose,
        "domain": "general",
        "tools_used": tools_found,
        "structure": "",
        "source_repo": full_name,
        "branch": branch,
        "manifest_path": manifest_path,
    }]


def connect_and_sync_source(
    repo_input: str,
    kind: str = "agent_repo",
    branch: str = "main",
    manifest_path: str = "",
    manifest_content: str = "",
) -> Dict[str, Any]:
    kind_clean = "tools_repo" if kind == "tools_repo" else "agent_repo"
    full_name, ssh_url = normalize_repo_identifier(repo_input)
    branch_clean = (branch or "main").strip()

    if (manifest_content or "").strip():
        resolved_path = (manifest_path or ("tools.md" if kind_clean == "tools_repo" else "agent.md")).strip()
        raw_text = manifest_content
        fetch_mode = "provided_manifest"
    else:
        resolved_path, raw_text = _resolve_manifest_from_github(
            full_name=full_name,
            branch=branch_clean,
            manifest_path=manifest_path,
            kind=kind_clean,
        )
        fetch_mode = "github_manifest"

    parsed_tools: List[Dict[str, Any]] = []
    parsed_agents: List[Dict[str, Any]] = []
    if kind_clean == "tools_repo":
        parsed_tools = parse_tools_manifest(raw_text, resolved_path, full_name, branch_clean)
    else:
        parsed_agents = parse_agent_manifest(raw_text, resolved_path, full_name, branch_clean)

    sources = list_sources()
    existing = next(
        (s for s in sources if (kind_clean == "tools_repo" and s.get("kind") == "tools_repo") or (s.get("kind") == kind_clean and s.get("full_name") == full_name)),
        None,
    )

    record = {
        "id": existing["id"] if existing else f"src-{uuid.uuid4().hex[:8]}",
        "kind": kind_clean,
        "full_name": full_name,
        "ssh_url": ssh_url,
        "branch": branch_clean,
        "manifest_path": resolved_path,
        "fetch_mode": fetch_mode,
        "raw_manifest": raw_text[:12000],
        "tools": parsed_tools,
        "agents": parsed_agents,
        "status": "SYNCED",
        "updated_at": _now_iso(),
    }

    if kind_clean == "tools_repo":
        sources = [s for s in sources if s.get("kind") != "tools_repo"]
        sources.insert(0, record)
    else:
        sources = [record if s["id"] == record["id"] else s for s in sources] if existing else sources + [record]

    _save_sources_list(sources)
    return record


def sync_existing_source(source_id: str) -> Dict[str, Any]:
    sources = list_sources()
    src = next((s for s in sources if s.get("id") == source_id), None)
    if not src:
        raise FileNotFoundError(f"GitHub source '{source_id}' not found.")
    # Re-fetch from GitHub unless it was purely local-only
    return connect_and_sync_source(
        repo_input=src["full_name"],
        kind=src["kind"],
        branch=src.get("branch", "main"),
        manifest_path=src.get("manifest_path", ""),
    )


def remove_source(source_id: str) -> bool:
    sources = list_sources()
    filtered = [s for s in sources if s.get("id") != source_id]
    if len(filtered) == len(sources):
        return False
    _save_sources_list(filtered)
    return True


def get_catalog_summary() -> Dict[str, Any]:
    sources = list_sources()
    tools_repo = next((s for s in sources if s.get("kind") == "tools_repo"), None)
    agent_repos = [s for s in sources if s.get("kind") == "agent_repo"]

    github_tools = list(tools_repo.get("tools", [])) if tools_repo else []
    prebuilt_agents: List[Dict[str, Any]] = []
    for ar in agent_repos:
        prebuilt_agents.extend(ar.get("agents", []))

    return {
        "tools_repo": tools_repo,
        "agent_repos": agent_repos,
        "github_tools": github_tools,
        "prebuilt_agents": prebuilt_agents,
    }
