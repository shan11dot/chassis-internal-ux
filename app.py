#!/usr/bin/env python3
"""
Chassis Internal — Master Agent & GitHub/VM CI/CD Console
Unified backend REST API + HTML frontend server.

Run:
    python3 app.py
    python3 app.py --host 127.0.0.1 --port 8000
"""
import argparse
import base64
import importlib.util
import json
import mimetypes
import os
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, unquote, urlparse

ROOT_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = ROOT_DIR / "frontend"
GITHUB_HELPER_DIR = ROOT_DIR / "github-helper"
DOC_HELPER_DIR = ROOT_DIR / "project-doc-helper"
TESTING_HELPER_DIR = ROOT_DIR / "testing-helper"

for path_entry in (str(ROOT_DIR), str(GITHUB_HELPER_DIR), str(DOC_HELPER_DIR), str(TESTING_HELPER_DIR)):
    if path_entry not in sys.path:
        sys.path.insert(0, path_entry)

from masteragent.config import settings as master_settings
from masteragent.master_graph import create_agent_from_prompt
from masteragent.tools import load_tools_registry
from masteragent.github_catalog import (
    connect_and_sync_source,
    delete_plan,
    get_catalog_summary,
    list_plans,
    remove_source,
    sync_existing_source,
)
from masteragent.planner import create_agent_build_plan

from store import find_repo, load_state, public_github_view, public_vm_view
from ssh_manager import (
    generate_github_ssh_key,
    save_github_ssh_key,
    test_github_ssh_connection,
    update_github_account,
)
from repo_manager import (
    connect_repository,
    fetch_github_account_repos,
    remove_repository,
)
from vm_manager import (
    add_or_update_vm,
    delete_vm,
    list_vms,
    test_vm_connection,
)
from cicd_agent import run_cicd_setup_agent
from doc_store import (
    add_or_update_developer,
    add_or_update_task,
    create_or_update_project,
    delete_developer,
    delete_project,
    delete_task,
    find_project,
    get_project_style_profile,
    load_doc_state,
)
from scope_parser import upload_project_scope
from task_planner import generate_tasks_for_project
from xlsx_exporter import export_project_tasks_to_xlsx
from timeline_advisor import evaluate_doc_recommendations, generate_ai_suggestions
import db as pg_db
from doc_generator import (
    append_project_context,
    delete_document,
    export_document_docx,
    generate_and_store_document,
    get_document_by_id,
    list_project_documents,
    markdown_to_printable_html,
    upload_reference_docx,
)
from test_store import delete_test_run, get_test_run, list_test_runs
from test_agent import inspect_swagger_and_doc, render_report_html, run_testing_helper_agent


def _list_generated_agents() -> List[Dict[str, Any]]:
    agents: List[Dict[str, Any]] = []
    base = master_settings.GENERATED_AGENTS_DIR
    if not base.exists():
        return agents

    for entry in sorted(base.iterdir()):
        if not entry.is_dir() or entry.name.startswith("__"):
            continue
        cfg_file = entry / "agent_config.json"
        agent_file = entry / "agent.py"
        cfg: Dict[str, Any] = {}
        if cfg_file.exists():
            try:
                cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
            except Exception:
                cfg = {}
        agents.append({
            "slug": entry.name,
            "agent_name": cfg.get("agent_name", entry.name),
            "domain": cfg.get("domain", "general"),
            "description": cfg.get("description", ""),
            "framework": cfg.get("framework", "LangGraph"),
            "tools_used": cfg.get("tools_used", []),
            "categories": cfg.get("categories", []),
            "created_at": cfg.get("created_at", ""),
            "has_agent_file": agent_file.exists(),
            "file_path": str(agent_file),
        })
    return agents


def _get_generated_agent_detail(slug: str) -> Dict[str, Any]:
    safe_slug = Path(slug).name
    agent_dir = master_settings.GENERATED_AGENTS_DIR / safe_slug
    agent_file = agent_dir / "agent.py"
    cfg_file = agent_dir / "agent_config.json"
    if not agent_dir.exists() or not agent_file.exists():
        raise FileNotFoundError(f"Generated agent '{safe_slug}' not found.")

    cfg: Dict[str, Any] = {}
    if cfg_file.exists():
        cfg = json.loads(cfg_file.read_text(encoding="utf-8"))

    return {
        "slug": safe_slug,
        "config": cfg,
        "code": agent_file.read_text(encoding="utf-8"),
        "file_path": str(agent_file),
    }


def _execute_generated_agent(slug: str, params: Dict[str, Any]) -> Dict[str, Any]:
    safe_slug = Path(slug).name
    agent_file = master_settings.GENERATED_AGENTS_DIR / safe_slug / "agent.py"
    if not agent_file.exists():
        raise FileNotFoundError(f"Generated agent '{safe_slug}' not found.")

    mod_name = f"generated_runtime_{safe_slug}"
    spec = importlib.util.spec_from_file_location(mod_name, str(agent_file))
    if not spec or not spec.loader:
        raise RuntimeError(f"Unable to load agent module from {agent_file}")

    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)

    run_fn = getattr(mod, "run_agent", None)
    if not callable(run_fn):
        raise RuntimeError(f"Agent '{safe_slug}' has no callable run_agent function.")

    result = run_fn(**params) if params else run_fn()
    return {"slug": safe_slug, "result": result}


class AppRequestHandler(BaseHTTPRequestHandler):
    server_version = "ChassisInternal-App/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        sys.stdout.write(f"[HTTP] {self.address_string()} - {format % args}\n")

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, message: str, status: int = HTTPStatus.BAD_REQUEST) -> None:
        self._send_json({"ok": False, "error": message}, status=status)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object.")
            return data
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON payload: {exc}") from exc

    def _serve_static(self, req_path: str) -> None:
        rel = req_path.lstrip("/") or "index.html"
        target = (FRONTEND_DIR / rel).resolve()
        if not str(target).startswith(str(FRONTEND_DIR.resolve())) or not target.exists() or not target.is_file():
            self._send_error_json(f"File not found: {req_path}", HTTPStatus.NOT_FOUND)
            return

        mime_type, _ = mimetypes.guess_type(str(target))
        content_type = mime_type or "application/octet-stream"
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8" if content_type.startswith("text/") or "javascript" in content_type else content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        try:
            if path == "/favicon.ico":
                self.send_response(HTTPStatus.NO_CONTENT)
                self.end_headers()
                return

            if not path.startswith("/api/"):
                self._serve_static(path)
                return

            if path == "/api/health":
                self._send_json({"ok": True, "service": "Chassis Internal Master Agent & CI/CD Backend"})
                return

            if path == "/api/overview":
                state = load_state()
                doc_state = load_doc_state()
                self._send_json({
                    "ok": True,
                    "tools_count": len(load_tools_registry()),
                    "agents_count": len(_list_generated_agents()),
                    "github": public_github_view(state["github"]),
                    "repos_count": len(state.get("repos", [])),
                    "vms_count": len(state.get("vms", [])),
                    "cicd_runs_count": len(state.get("cicd_runs", [])),
                    "projects_count": len(doc_state.get("projects", [])),
                    "docs_count": len(doc_state.get("documents", [])),
                    "testing_runs_count": len(list_test_runs()),
                    "db_connected": pg_db.is_db_connected(),
                })
                return

            if path == "/api/master/tools":
                cat = get_catalog_summary()
                local_tools = load_tools_registry()
                self._send_json({
                    "ok": True,
                    "tools": local_tools,
                    "github_tools": cat.get("github_tools", []),
                    "tools_repo": cat.get("tools_repo"),
                })
                return

            if path == "/api/master/github-sources":
                self._send_json({"ok": True, **get_catalog_summary()})
                return

            if path == "/api/master/plans":
                self._send_json({"ok": True, "plans": list_plans()})
                return

            if path.startswith("/api/master/plans/") and path.endswith("/download"):
                plan_id = path[len("/api/master/plans/"):-len("/download")].strip("/")
                plan = next((p for p in list_plans() if p.get("id") == plan_id), None)
                if not plan:
                    self._send_error_json(f"Plan '{plan_id}' not found.", HTTPStatus.NOT_FOUND)
                    return
                md_bytes = (plan.get("plan_markdown") or "").encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/markdown; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="{plan_id}-build-plan.md"')
                self.send_header("Content-Length", str(len(md_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(md_bytes)
                return

            if path == "/api/master/agents":
                self._send_json({"ok": True, "agents": _list_generated_agents()})
                return

            if path.startswith("/api/master/agents/"):
                slug = path.split("/api/master/agents/", 1)[1].strip("/")
                if "/" not in slug and slug:
                    self._send_json({"ok": True, "agent": _get_generated_agent_detail(slug)})
                    return

            if path == "/api/github/status":
                state = load_state()
                self._send_json({
                    "ok": True,
                    "github": public_github_view(state["github"]),
                    "repos": state.get("repos", []),
                })
                return

            if path == "/api/github/repos":
                state = load_state()
                self._send_json({"ok": True, "repos": state.get("repos", [])})
                return

            if path == "/api/vms":
                self._send_json({"ok": True, "vms": list_vms()})
                return

            if path == "/api/cicd/runs":
                state = load_state()
                self._send_json({
                    "ok": True,
                    "runs": state.get("cicd_runs", []),
                    "deployment_records": state.get("deployment_records", []),
                })
                return

            if path == "/api/cicd/deployments":
                state = load_state()
                self._send_json({"ok": True, "deployments": state.get("deployment_records", [])})
                return

            if path == "/api/docs/projects":
                doc_state = load_doc_state()
                docs = doc_state.get("documents", [])
                projects_out = []
                for proj in doc_state.get("projects", []):
                    advice = evaluate_doc_recommendations(proj, docs)
                    projects_out.append({**proj, "advisor": advice})
                self._send_json({"ok": True, "projects": projects_out})
                return

            if path.startswith("/api/docs/projects/") and path.endswith("/advisor"):
                project_id = path[len("/api/docs/projects/"):-len("/advisor")].strip("/")
                doc_state = load_doc_state()
                proj = find_project(doc_state, project_id)
                if not proj:
                    self._send_error_json(f"Project '{project_id}' not found.", HTTPStatus.NOT_FOUND)
                    return
                advice = evaluate_doc_recommendations(proj, doc_state.get("documents", []))
                self._send_json({"ok": True, "advisor": advice})
                return

            if path.startswith("/api/docs/projects/") and path.endswith("/documents"):
                project_id = path[len("/api/docs/projects/"):-len("/documents")].strip("/")
                self._send_json({"ok": True, "documents": list_project_documents(project_id)})
                return

            if path.startswith("/api/docs/projects/") and path.endswith("/style-profile"):
                project_id = path[len("/api/docs/projects/"):-len("/style-profile")].strip("/")
                doc_state = load_doc_state()
                proj = find_project(doc_state, project_id)
                if not proj:
                    self._send_error_json(f"Project '{project_id}' not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"ok": True, "style_profile": get_project_style_profile(proj)})
                return

            if path.startswith("/api/docs/projects/") and path.endswith("/developers"):
                project_id = path[len("/api/docs/projects/"):-len("/developers")].strip("/")
                doc_state = load_doc_state()
                proj = find_project(doc_state, project_id)
                if not proj:
                    self._send_error_json(f"Project '{project_id}' not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"ok": True, "developers": proj.get("developers", [])})
                return

            if path.startswith("/api/docs/projects/") and path.endswith("/tasks"):
                project_id = path[len("/api/docs/projects/"):-len("/tasks")].strip("/")
                doc_state = load_doc_state()
                proj = find_project(doc_state, project_id)
                if not proj:
                    self._send_error_json(f"Project '{project_id}' not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"ok": True, "tasks": proj.get("tasks", [])})
                return

            if path.startswith("/api/docs/projects/") and path.endswith("/tasks/export"):
                project_id = path[len("/api/docs/projects/"):-len("/tasks/export")].strip("/")
                doc_state = load_doc_state()
                proj = find_project(doc_state, project_id)
                if not proj:
                    self._send_error_json(f"Project '{project_id}' not found.", HTTPStatus.NOT_FOUND)
                    return
                xlsx_bytes = export_project_tasks_to_xlsx(proj)
                safe_slug = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in (proj.get("id") or "project"))
                dl_name = f"{safe_slug}-tasks.xlsx"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                self.send_header("Content-Disposition", f'attachment; filename="{dl_name}"')
                self.send_header("Content-Length", str(len(xlsx_bytes)))
                self.end_headers()
                self.wfile.write(xlsx_bytes)
                return

            if path.startswith("/api/docs/documents/") and path.endswith("/download"):
                doc_id = path[len("/api/docs/documents/"):-len("/download")].strip("/")
                qs = parse_qs(parsed.query or "")
                fmt = (qs.get("format", ["md"])[0] or "md").lower()
                if fmt == "docx":
                    doc, content_bytes = export_document_docx(doc_id)
                    base_name = Path(doc.get("filename", f"{doc_id}.md")).stem
                    content_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    dl_name = f"{base_name}.docx"
                elif fmt == "html":
                    doc = get_document_by_id(doc_id)
                    base_name = Path(doc.get("filename", f"{doc_id}.md")).stem
                    content_bytes = markdown_to_printable_html(doc, doc.get("content", "")).encode("utf-8")
                    content_type = "text/html; charset=utf-8"
                    dl_name = f"{base_name}.html"
                else:
                    doc = get_document_by_id(doc_id)
                    base_name = Path(doc.get("filename", f"{doc_id}.md")).stem
                    content_bytes = (doc.get("content", "")).encode("utf-8")
                    content_type = "text/markdown; charset=utf-8"
                    dl_name = f"{base_name}.md"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Disposition", f'attachment; filename="{dl_name}"')
                self.send_header("Content-Length", str(len(content_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(content_bytes)
                return

            if path.startswith("/api/docs/documents/"):
                doc_id = path[len("/api/docs/documents/"):].strip("/")
                if "/" not in doc_id and doc_id:
                    self._send_json({"ok": True, "document": get_document_by_id(doc_id)})
                    return

            if path == "/api/testing/runs":
                self._send_json({"ok": True, "runs": list_test_runs()})
                return

            if path.startswith("/api/testing/runs/") and path.endswith("/download"):
                run_id = path[len("/api/testing/runs/"):-len("/download")].strip("/")
                run = get_test_run(run_id)
                if not run:
                    self._send_error_json(f"Test run '{run_id}' not found.", HTTPStatus.NOT_FOUND)
                    return
                qs = parse_qs(parsed.query or "")
                fmt = (qs.get("format", ["md"])[0] or "md").lower()
                if fmt == "html":
                    content_bytes = render_report_html(run).encode("utf-8")
                    ctype = "text/html; charset=utf-8"
                    dl_name = f"{run_id}-report.html"
                elif fmt == "json":
                    content_bytes = json.dumps(run, indent=2, default=str).encode("utf-8")
                    ctype = "application/json; charset=utf-8"
                    dl_name = f"{run_id}-report.json"
                else:
                    content_bytes = (run.get("report_markdown") or "").encode("utf-8")
                    ctype = "text/markdown; charset=utf-8"
                    dl_name = f"{run_id}-report.md"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Disposition", f'attachment; filename="{dl_name}"')
                self.send_header("Content-Length", str(len(content_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(content_bytes)
                return

            if path.startswith("/api/testing/runs/"):
                run_id = path[len("/api/testing/runs/"):].strip("/")
                if "/" not in run_id and run_id:
                    run = get_test_run(run_id)
                    if not run:
                        self._send_error_json(f"Test run '{run_id}' not found.", HTTPStatus.NOT_FOUND)
                        return
                    self._send_json({"ok": True, "run": run})
                    return

            if path == "/api/testing/demo/health":
                self._send_json({"ok": True, "status": "healthy", "service": "chassis-demo-api", "version": "1.0.0"})
                return

            if path == "/api/testing/demo/openapi.json":
                host_hdr = self.headers.get("Host") or "127.0.0.1:4302"
                self._send_json({
                    "openapi": "3.0.3",
                    "info": {"title": "Chassis Demo Orders API", "version": "1.0.0"},
                    "servers": [{"url": f"http://{host_hdr}"}],
                    "paths": {
                        "/api/testing/demo/health": {
                            "get": {
                                "summary": "Service health check",
                                "responses": {
                                    "200": {
                                        "description": "Healthy",
                                        "content": {"application/json": {"example": {"ok": True, "status": "healthy"}}},
                                    }
                                },
                            }
                        },
                        "/api/testing/demo/orders": {
                            "post": {
                                "summary": "Create customer order",
                                "requestBody": {
                                    "required": True,
                                    "content": {
                                        "application/json": {
                                            "schema": {
                                                "type": "object",
                                                "required": ["customer_id", "amount"],
                                                "properties": {
                                                    "customer_id": {"type": "string"},
                                                    "amount": {"type": "number"},
                                                    "currency": {"type": "string"},
                                                },
                                            },
                                            "example": {"customer_id": "cust_101", "amount": 149.5, "currency": "USD"},
                                        }
                                    },
                                },
                                "responses": {
                                    "201": {
                                        "description": "Order created",
                                        "content": {"application/json": {"example": {"ok": True, "order_id": "ord_001", "status": "CREATED"}}},
                                    },
                                    "422": {"description": "Validation error"},
                                },
                            }
                        },
                    },
                })
                return

            self._send_error_json(f"Unknown endpoint: {path}", HTTPStatus.NOT_FOUND)

        except FileNotFoundError as exc:
            self._send_error_json(str(exc), HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_error_json(str(exc), HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        try:
            body = self._read_json_body()

            if path == "/api/master/plan":
                prompt = (body.get("prompt") or "").strip()
                if not prompt:
                    self._send_error_json("Prompt is required.", HTTPStatus.BAD_REQUEST)
                    return
                plan = create_agent_build_plan(prompt=prompt, use_llm=bool(body.get("use_llm", True)))
                self._send_json({"ok": True, "plan": plan}, status=HTTPStatus.CREATED)
                return

            if path == "/api/master/github-sources":
                src = connect_and_sync_source(
                    repo_input=body.get("repo", ""),
                    kind=body.get("kind", "agent_repo"),
                    branch=body.get("branch", "main"),
                    manifest_path=body.get("manifest_path", ""),
                    manifest_content=body.get("manifest_content", ""),
                )
                self._send_json({"ok": True, "source": src, **get_catalog_summary()}, status=HTTPStatus.CREATED)
                return

            if path.startswith("/api/master/github-sources/") and path.endswith("/sync"):
                src_id = path[len("/api/master/github-sources/"):-len("/sync")].strip("/")
                src = sync_existing_source(src_id)
                self._send_json({"ok": True, "source": src, **get_catalog_summary()})
                return

            if path == "/api/master/create":
                prompt = (body.get("prompt") or "").strip()
                if not prompt:
                    self._send_error_json("Prompt is required.", HTTPStatus.BAD_REQUEST)
                    return
                state = create_agent_from_prompt(prompt)
                self._send_json({
                    "ok": True,
                    "report": state.get("final_report", {}),
                    "agent_spec": state.get("agent_spec", {}),
                    "generated_code": state.get("generated_code", ""),
                    "generated_agent_file": state.get("generated_agent_file", ""),
                    "logs": state.get("logs", []),
                })
                return

            if path.startswith("/api/master/agents/") and path.endswith("/run"):
                slug = path[len("/api/master/agents/"):-len("/run")].strip("/")
                params = body.get("params") if isinstance(body.get("params"), dict) else {}
                out = _execute_generated_agent(slug, params)
                self._send_json({"ok": True, **out})
                return

            if path == "/api/github/ssh/save":
                gh = save_github_ssh_key(
                    private_key=body.get("private_key", ""),
                    label=body.get("label", "github-default"),
                    username=body.get("username"),
                    pat_token=body.get("pat_token"),
                )
                self._send_json({"ok": True, "github": gh})
                return

            if path == "/api/github/ssh/generate":
                gh = generate_github_ssh_key(
                    label=body.get("label", "chassis-github"),
                    comment=body.get("comment", "chassis-github-helper"),
                    username=body.get("username"),
                )
                self._send_json({"ok": True, "github": gh})
                return

            if path == "/api/github/account":
                gh = update_github_account(
                    username=body.get("username"),
                    pat_token=body.get("pat_token"),
                )
                self._send_json({"ok": True, "github": gh})
                return

            if path == "/api/github/ssh/test":
                res = test_github_ssh_connection()
                self._send_json({"ok": True, **res})
                return

            if path == "/api/github/repos/discover":
                res = fetch_github_account_repos(
                    username=body.get("username"),
                    pat_token=body.get("pat_token"),
                )
                self._send_json({"ok": True, **res})
                return

            if path == "/api/github/repos/connect":
                repo = connect_repository(
                    repo_input=body.get("repo", ""),
                    target_branch=body.get("target_branch", "dev"),
                    verify_ssh=bool(body.get("verify_ssh", True)),
                )
                self._send_json({"ok": True, "repo": repo})
                return

            if path.startswith("/api/github/repos/") and path.endswith("/refresh"):
                repo_id = path[len("/api/github/repos/"):-len("/refresh")].strip("/")
                state = load_state()
                existing = find_repo(state, repo_id)
                if not existing:
                    self._send_error_json(f"Repository '{repo_id}' not found.", HTTPStatus.NOT_FOUND)
                    return
                updated = connect_repository(
                    repo_input=existing["full_name"],
                    target_branch=existing.get("target_branch", "dev"),
                    verify_ssh=True,
                )
                self._send_json({"ok": True, "repo": updated})
                return

            if path == "/api/vms":
                vm = add_or_update_vm(body)
                self._send_json({"ok": True, "vm": vm}, status=HTTPStatus.CREATED)
                return

            if path.startswith("/api/vms/") and path.endswith("/test"):
                vm_id = path[len("/api/vms/"):-len("/test")].strip("/")
                vm = test_vm_connection(vm_id)
                self._send_json({"ok": True, "vm": vm})
                return

            if path == "/api/cicd/run":
                run_res = run_cicd_setup_agent(
                    repo_id=body.get("repo_id", ""),
                    vm_id=body.get("vm_id", ""),
                    branch=body.get("branch", "dev"),
                    mode=body.get("mode", "dry_run"),
                    push_to_dev=bool(body.get("push_to_dev", False)),
                    provision_vm=bool(body.get("provision_vm", False)),
                    approve_routing=bool(body.get("approve_routing", False)),
                    create_dev_if_missing=bool(body.get("create_dev_if_missing", False)),
                    app_port=body.get("app_port"),
                    hostname=body.get("hostname", ""),
                    acr_repo=body.get("acr_repo", ""),
                    runner_label=body.get("runner_label", "algorizz-self-hosted-runner"),
                    gh_env=body.get("gh_env", "development"),
                    health_path=body.get("health_path", ""),
                )
                self._send_json({"ok": True, "run": run_res})
                return

            if path == "/api/docs/projects":
                proj = create_or_update_project(body)
                doc_state = load_doc_state()
                advice = evaluate_doc_recommendations(proj, doc_state.get("documents", []))
                self._send_json({"ok": True, "project": {**proj, "advisor": advice}}, status=HTTPStatus.CREATED)
                return

            if path.startswith("/api/docs/projects/") and path.endswith("/context"):
                project_id = path[len("/api/docs/projects/"):-len("/context")].strip("/")
                proj = append_project_context(
                    project_id=project_id,
                    pasted_output=body.get("pasted_output", ""),
                    source_tool=body.get("source_tool", "antigravity/claude"),
                    doc_type=body.get("doc_type", "context"),
                )
                doc_state = load_doc_state()
                advice = evaluate_doc_recommendations(proj, doc_state.get("documents", []))
                self._send_json({"ok": True, "project": {**proj, "advisor": advice}})
                return

            if path.startswith("/api/docs/projects/") and path.endswith("/suggestions"):
                project_id = path[len("/api/docs/projects/"):-len("/suggestions")].strip("/")
                res = generate_ai_suggestions(project_id)
                self._send_json({"ok": True, **res})
                return

            if path.startswith("/api/docs/projects/") and path.endswith("/reference-docx"):
                project_id = path[len("/api/docs/projects/"):-len("/reference-docx")].strip("/")
                b64 = (body.get("content_base64") or "").strip()
                filename = Path((body.get("filename") or "reference.docx").strip()).name or "reference.docx"
                if not b64:
                    self._send_error_json("content_base64 of the .docx file is required.", HTTPStatus.BAD_REQUEST)
                    return
                if "," in b64 and b64.startswith("data:"):
                    b64 = b64.split(",", 1)[1]
                try:
                    docx_bytes = base64.b64decode(b64)
                except Exception as exc:
                    self._send_error_json(f"Invalid base64 payload: {exc}", HTTPStatus.BAD_REQUEST)
                    return
                proj = upload_reference_docx(project_id=project_id, docx_bytes=docx_bytes, filename=filename)
                doc_state = load_doc_state()
                advice = evaluate_doc_recommendations(proj, doc_state.get("documents", []))
                self._send_json({
                    "ok": True,
                    "project": {**proj, "advisor": advice},
                    "style_profile": proj.get("style_profile", {}),
                })
                return

            if path.startswith("/api/docs/projects/") and path.endswith("/scope"):
                project_id = path[len("/api/docs/projects/"):-len("/scope")].strip("/")
                b64 = (body.get("content_base64") or "").strip()
                filename = Path((body.get("filename") or "scope.pdf").strip()).name or "scope.pdf"
                if not b64:
                    self._send_error_json("content_base64 of the .pdf or .docx scope file is required.", HTTPStatus.BAD_REQUEST)
                    return
                if "," in b64 and b64.startswith("data:"):
                    b64 = b64.split(",", 1)[1]
                try:
                    file_bytes = base64.b64decode(b64)
                except Exception as exc:
                    self._send_error_json(f"Invalid base64 payload: {exc}", HTTPStatus.BAD_REQUEST)
                    return
                result = upload_project_scope(project_id=project_id, file_bytes=file_bytes, filename=filename)
                proj = result["project"]
                doc_state = load_doc_state()
                advice = evaluate_doc_recommendations(proj, doc_state.get("documents", []))
                self._send_json({
                    "ok": True,
                    "project": {**proj, "advisor": advice},
                    "scope_filename": result["scope_filename"],
                    "characters_extracted": result["characters_extracted"],
                    "preview": result["preview"],
                })
                return

            if path.startswith("/api/docs/projects/") and path.endswith("/developers"):
                project_id = path[len("/api/docs/projects/"):-len("/developers")].strip("/")
                dev = add_or_update_developer(project_id, body)
                doc_state = load_doc_state()
                proj = find_project(doc_state, project_id)
                self._send_json({"ok": True, "developer": dev, "developers": (proj or {}).get("developers", [])}, status=HTTPStatus.CREATED)
                return

            if path.startswith("/api/docs/projects/") and path.endswith("/tasks/generate"):
                project_id = path[len("/api/docs/projects/"):-len("/tasks/generate")].strip("/")
                gen_result = generate_tasks_for_project(project_id)
                self._send_json({"ok": True, **gen_result})
                return

            if path.startswith("/api/docs/projects/") and path.endswith("/tasks"):
                project_id = path[len("/api/docs/projects/"):-len("/tasks")].strip("/")
                task = add_or_update_task(project_id, body)
                doc_state = load_doc_state()
                proj = find_project(doc_state, project_id)
                self._send_json({"ok": True, "task": task, "tasks": (proj or {}).get("tasks", [])}, status=HTTPStatus.CREATED)
                return

            if path.startswith("/api/docs/projects/") and path.endswith("/generate"):
                project_id = path[len("/api/docs/projects/"):-len("/generate")].strip("/")
                doc = generate_and_store_document(
                    project_id=project_id,
                    doc_type=body.get("doc_type", "arch"),
                    pasted_output=body.get("pasted_output", ""),
                    title=body.get("title", ""),
                    source_tool=body.get("source_tool", "antigravity/claude"),
                    save_to_context=bool(body.get("save_to_context", True)),
                    use_llm=bool(body.get("use_llm", True)),
                )
                self._send_json({"ok": True, "document": doc}, status=HTTPStatus.CREATED)
                return

            if path in ("/api/testing/inspect", "/api/testing/run"):
                doc_b64 = (body.get("doc_base64") or "").strip()
                doc_bytes = None
                if doc_b64:
                    if "," in doc_b64 and doc_b64.startswith("data:"):
                        doc_b64 = doc_b64.split(",", 1)[1]
                    try:
                        doc_bytes = base64.b64decode(doc_b64)
                    except Exception as exc:
                        self._send_error_json(f"Invalid base64 document payload: {exc}", HTTPStatus.BAD_REQUEST)
                        return

                if path == "/api/testing/inspect":
                    info = inspect_swagger_and_doc(
                        swagger_url=body.get("swagger_url", ""),
                        base_url_override=body.get("base_url", ""),
                        auth_header=body.get("auth_header", ""),
                        doc_bytes=doc_bytes,
                        doc_filename=body.get("doc_filename", ""),
                        inline_input_json=body.get("inline_input_json", ""),
                        inline_output_json=body.get("inline_output_json", ""),
                    )
                    self._send_json({"ok": True, **info})
                    return

                run_res = run_testing_helper_agent(
                    swagger_url=body.get("swagger_url", ""),
                    base_url_override=body.get("base_url", ""),
                    auth_header=body.get("auth_header", ""),
                    doc_bytes=doc_bytes,
                    doc_filename=body.get("doc_filename", ""),
                    inline_input_json=body.get("inline_input_json", ""),
                    inline_output_json=body.get("inline_output_json", ""),
                    selected_endpoint_ids=body.get("selected_endpoint_ids"),
                    categories=body.get("categories"),
                    use_llm=bool(body.get("use_llm", True)),
                )
                self._send_json({"ok": True, "run": run_res}, status=HTTPStatus.CREATED)
                return

            if path == "/api/testing/demo/orders":
                cust = body.get("customer_id")
                amt = body.get("amount")
                if not isinstance(cust, str) or not cust.strip() or not isinstance(amt, (int, float)) or isinstance(amt, bool) or amt <= 0:
                    self._send_error_json("customer_id (non-empty string) and positive numeric amount are required.", HTTPStatus.UNPROCESSABLE_ENTITY)
                    return
                self._send_json({
                    "ok": True,
                    "order_id": "ord_demo_101",
                    "customer_id": cust.strip(),
                    "amount": amt,
                    "currency": body.get("currency", "USD"),
                    "status": "CREATED",
                }, status=HTTPStatus.CREATED)
                return

            self._send_error_json(f"Unknown endpoint: {path}", HTTPStatus.NOT_FOUND)

        except ValueError as exc:
            self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
        except FileNotFoundError as exc:
            self._send_error_json(str(exc), HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_error_json(str(exc), HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        try:
            body = self._read_json_body()
            if path.startswith("/api/vms/"):
                vm_id = path[len("/api/vms/"):].strip("/")
                vm = add_or_update_vm(body, vm_id=vm_id)
                self._send_json({"ok": True, "vm": vm})
                return
            if path.startswith("/api/docs/projects/"):
                sub = path[len("/api/docs/projects/"):].strip("/")
                parts = [p for p in sub.split("/") if p]
                if len(parts) == 3 and parts[1] == "developers":
                    project_id, _, dev_id = parts
                    dev = add_or_update_developer(project_id, body, dev_id=dev_id)
                    doc_state = load_doc_state()
                    proj = find_project(doc_state, project_id)
                    self._send_json({"ok": True, "developer": dev, "developers": (proj or {}).get("developers", [])})
                    return
                if len(parts) == 3 and parts[1] == "tasks":
                    project_id, _, task_id = parts
                    task = add_or_update_task(project_id, body, task_id=task_id)
                    doc_state = load_doc_state()
                    proj = find_project(doc_state, project_id)
                    self._send_json({"ok": True, "task": task, "tasks": (proj or {}).get("tasks", [])})
                    return
                project_id = parts[0] if parts else ""
                proj = create_or_update_project(body, project_id=project_id)
                doc_state = load_doc_state()
                advice = evaluate_doc_recommendations(proj, doc_state.get("documents", []))
                self._send_json({"ok": True, "project": {**proj, "advisor": advice}})
                return
            self._send_error_json(f"Unknown endpoint: {path}", HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_error_json(str(exc), HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        try:
            if path.startswith("/api/github/repos/"):
                repo_id = path[len("/api/github/repos/"):].strip("/")
                removed = remove_repository(repo_id)
                if not removed:
                    self._send_error_json(f"Repository '{repo_id}' not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"ok": True, "removed": repo_id})
                return

            if path.startswith("/api/vms/"):
                vm_id = path[len("/api/vms/"):].strip("/")
                removed = delete_vm(vm_id)
                if not removed:
                    self._send_error_json(f"VM '{vm_id}' not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"ok": True, "removed": vm_id})
                return

            if path.startswith("/api/docs/projects/"):
                sub = path[len("/api/docs/projects/"):].strip("/")
                parts = [p for p in sub.split("/") if p]
                if len(parts) == 3 and parts[1] == "developers":
                    project_id, _, dev_id = parts
                    removed = delete_developer(project_id, dev_id)
                    if not removed:
                        self._send_error_json(f"Developer '{dev_id}' not found.", HTTPStatus.NOT_FOUND)
                        return
                    self._send_json({"ok": True, "removed": dev_id})
                    return
                if len(parts) == 3 and parts[1] == "tasks":
                    project_id, _, task_id = parts
                    removed = delete_task(project_id, task_id)
                    if not removed:
                        self._send_error_json(f"Task '{task_id}' not found.", HTTPStatus.NOT_FOUND)
                        return
                    self._send_json({"ok": True, "removed": task_id})
                    return
                project_id = parts[0] if parts else ""
                removed = delete_project(project_id)
                if not removed:
                    self._send_error_json(f"Project '{project_id}' not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"ok": True, "removed": project_id})
                return

            if path.startswith("/api/docs/documents/"):
                doc_id = path[len("/api/docs/documents/"):].strip("/")
                removed = delete_document(doc_id)
                if not removed:
                    self._send_error_json(f"Document '{doc_id}' not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"ok": True, "removed": doc_id})
                return

            if path.startswith("/api/master/github-sources/"):
                src_id = path[len("/api/master/github-sources/"):].strip("/")
                removed = remove_source(src_id)
                if not removed:
                    self._send_error_json(f"GitHub source '{src_id}' not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"ok": True, "removed": src_id})
                return

            if path.startswith("/api/master/plans/"):
                plan_id = path[len("/api/master/plans/"):].strip("/")
                removed = delete_plan(plan_id)
                if not removed:
                    self._send_error_json(f"Plan '{plan_id}' not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"ok": True, "removed": plan_id})
                return

            if path.startswith("/api/testing/runs/"):
                run_id = path[len("/api/testing/runs/"):].strip("/")
                removed = delete_test_run(run_id)
                if not removed:
                    self._send_error_json(f"Test run '{run_id}' not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"ok": True, "removed": run_id})
                return

            self._send_error_json(f"Unknown endpoint: {path}", HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_error_json(str(exc), HTTPStatus.INTERNAL_SERVER_ERROR)


def create_server(host: str = "127.0.0.1", port: int = 8000) -> ThreadingHTTPServer:
    ThreadingHTTPServer.allow_reuse_address = True
    ThreadingHTTPServer.request_queue_size = 64
    return ThreadingHTTPServer((host, port), AppRequestHandler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Chassis Internal Master Agent + GitHub/VM CI/CD Server")
    parser.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"), help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")), help="Port (default: 8000)")
    args = parser.parse_args()

    server = create_server(host=args.host, port=args.port)
    print("=" * 72)
    print("  Chassis Internal — Master Agent & GitHub/VM CI/CD Console")
    print(f"  Frontend + Backend running at: http://{args.host}:{args.port}")
    print("=" * 72)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
