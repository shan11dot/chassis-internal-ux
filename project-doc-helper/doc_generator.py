"""
Context Storage & Document Generator for project-doc-helper.
Takes pasted outputs from Antigravity, Claude, or other AI tools, merges them into
persistent Project Context, and synthesizes downloadable Architecture Docs,
Technical Docs, and Weekly Reports in Markdown and HTML formats.
"""
import html
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from docx_analyzer import analyze_reference_docx
from docx_exporter import export_markdown_to_docx_bytes
from llm_client import call_env_llm
from prompt_library import DOC_TYPE_LABELS
from doc_store import (
    DOCS_DIR,
    _LOCK,
    ensure_dirs,
    find_document,
    find_project,
    get_project_style_profile,
    load_doc_state,
    new_id,
    now_iso,
    sanitize_slug,
    save_doc_state,
    save_project_reference_template,
)
from timeline_advisor import compute_timeline_metrics


def _extract_tech_stack_hint(text: str) -> str:
    known = [
        "Python", "FastAPI", "Flask", "Django", "LangGraph", "Node.js", "React",
        "Next.js", "TypeScript", "JavaScript", "Docker", "Kubernetes", "PostgreSQL",
        "Redis", "MongoDB", "SQLite", "Go", "GitHub Actions", "SSH",
    ]
    found = [k for k in known if re.search(rf"\b{re.escape(k)}\b", text, re.IGNORECASE)]
    return ", ".join(found[:8])


def append_project_context(
    project_id: str,
    pasted_output: str,
    source_tool: str = "antigravity/claude",
    doc_type: str = "context",
) -> Dict[str, Any]:
    """Store pasted AI output into the project's persistent context history."""
    text = (pasted_output or "").strip()
    if not text:
        raise ValueError("Pasted AI output cannot be empty.")

    with _LOCK:
        state = load_doc_state()
        project = find_project(state, project_id)
        if not project:
            raise ValueError(f"Project '{project_id}' not found.")

        entry = {
            "id": new_id("ctx"),
            "source": source_tool.strip() or "ai_tool",
            "doc_type": doc_type,
            "content": text,
            "added_at": now_iso(),
        }
        entries = list(project.get("context_entries", []))
        entries.append(entry)
        project["context_entries"] = entries

        stamp = now_iso()
        header = f"### Context Snapshot ({doc_type.upper()} via {entry['source']} @ {stamp})"
        existing_merged = (project.get("merged_context") or "").strip()
        project["merged_context"] = (
            f"{existing_merged}\n\n{header}\n{text}" if existing_merged else f"{header}\n{text}"
        )

        if not project.get("tech_stack"):
            hint = _extract_tech_stack_hint(text)
            if hint:
                project["tech_stack"] = hint

        project["updated_at"] = stamp
        save_doc_state(state)
        return project


def _synthesize_markdown_document(
    project: Dict[str, Any],
    doc_type: str,
    pasted_output: str,
    title: str,
    week_number: int,
    source_tool: str,
    use_llm: bool = True,
    style_profile: Optional[Dict[str, Any]] = None,
) -> tuple[str, str]:
    """Assemble standardized Architecture, Technical, or Weekly Report Markdown using `.env` LLM with fallback."""
    label = DOC_TYPE_LABELS.get(doc_type, "Project Document")
    doc_title = title.strip() or f"{project['name']} — {label}"
    if doc_type == "weekly" and not title.strip():
        doc_title = f"{project['name']} — Week {week_number} Engineering Report"

    stored_ctx = (project.get("merged_context") or "").strip()
    pasted = (pasted_output or "").strip()

    if use_llm:
        section_guidance = {
            "arch": (
                "Write a crisp, well-structured Architecture Document in Markdown with: "
                "1) Executive & System Overview, 2) Component Architecture Table, "
                "3) Data Flow & Mermaid Diagram (`flowchart TD`), 4) Storage & Persistence (PostgreSQL/State), "
                "5) Security & Integration Boundaries, 6) Deployment & Scalability Notes."
            ),
            "tech": (
                "Write comprehensive Developer Technical Documentation in Markdown with: "
                "1) Architecture & Module Map Table, 2) Environment Setup & Configuration, "
                "3) API / Interface Reference Table, 4) Data Schema & Storage Details, "
                "5) Error Handling & Testing Runbook, 6) Known Debt & Next Steps."
            ),
            "weekly": (
                f"Write a polished Week {week_number} Engineering Weekly Report in Markdown with: "
                "1) Executive Summary, 2) Key Deliverables Completed (table or bullets), "
                "3) Technical & Context Highlights, 4) QA / Testing / Deployment Status, "
                "5) Risks & Blockers, 6) Plan for Next Week."
            ),
            "runbook": (
                "Follow the exact Dev Deployment Runbook structure in clean Markdown with tables and fenced code blocks: "
                "1) How to use this runbook & Placeholder Reference Table (<PROJECT_NAME>, <PROJECT_SLUG>, <BRANCH>, <SERVICE_NAME>, <CONTAINER_NAME>, <COMPOSE_PROJECT>, <DEPLOY_PATH>, <HOST_PORT>, <CONTAINER_PORT>, <HEALTH_PATH>, <HOSTNAME>, <BASE_IMAGE>), "
                "2) Architecture (Request flow & Deploy flow code blocks + Files on VPS), "
                "3) Step 1: Project Inventory Table, "
                "4) Step 2: Dockerfile & .dockerignore, "
                "5) Step 3-4: Free Host Port Allocation & docker-compose.dev.yml, "
                "6) Step 5-6: GitHub Environment Variables/Secrets Table & .github/workflows/hostinger-dev.yaml, "
                "7) Steps 7-9: DNS A Record Table, Nginx Reverse Proxy & Certbot SSL, "
                "8) Verification Checklist, Troubleshooting Table, Agent Phases (A-F) Table, Safety Rules (1-12), and Deployment Record JSON."
            ),
        }.get(doc_type, "Write clean structured Markdown documentation.")

        sp = style_profile if isinstance(style_profile, dict) else {}
        ref_style_block = ""
        if sp:
            ref_sections = ", ".join(sp.get("outline_sections") or [])
            ref_guidelines = "\n".join(f"- {g}" for g in (sp.get("format_guidelines") or []))
            ref_style_block = (
                f"\nReference Template Format ({sp.get('source_filename', 'reference.docx')}):\n"
                f"- Style Summary: {sp.get('style_summary', '')}\n"
                f"- Tone: {sp.get('tone', '')}\n"
                + (f"- Reference Headings: {ref_sections}\n" if ref_sections else "")
                + (f"- Guidelines:\n{ref_guidelines}\n" if ref_guidelines else "")
            )

        llm_prompt = f"""Format and synthesize a clean, production-grade **{label}** titled "{doc_title}".

Project Metadata:
- Project: {project.get('name')}
- Description: {project.get('description') or 'N/A'}
- Repository: {project.get('repo_name') or 'Workspace'}
- Timeline: Week {week_number} | Phase: {project.get('phase', 'kickoff')} | Dates: {project.get('start_date')} -> {project.get('target_end_date') or 'Ongoing'}
- Tech Stack: {project.get('tech_stack') or 'See context'}
{ref_style_block}
Instructions:
{section_guidance}
- Output ONLY clean Markdown starting with `# {doc_title}` and a metadata summary table.
- Ground every claim strictly in the provided context and notes; do not invent nonexistent files or endpoints.

Stored Project Context:
\"\"\"
{stored_ctx[-4500:] if stored_ctx else 'None'}
\"\"\"

Latest Developer / AI Notes:
\"\"\"
{pasted[-4500:] if pasted else 'Use stored project context above.'}
\"\"\"
"""
        llm_res = call_env_llm(
            prompt=llm_prompt,
            system_prompt="You are a principal software architect and technical writer producing clean, executive-ready Markdown documents.",
            temperature=0.3,
            timeout=35,
        )
        if llm_res.get("ok") and llm_res.get("content", "").strip():
            return llm_res["content"].strip() + "\n", f"env-llm ({llm_res.get('model', 'gpt-4o')})"

    meta_block = (
        f"# {doc_title}\n\n"
        f"| Field | Value |\n"
        f"| :--- | :--- |\n"
        f"| **Project** | {project.get('name')} |\n"
        f"| **Document Type** | {label} |\n"
        f"| **Timeline** | Week {week_number} (Phase: `{project.get('phase', 'kickoff')}`) |\n"
        f"| **Start / Target Dates** | {project.get('start_date', '-')} &rarr; {project.get('target_end_date') or 'Ongoing'} |\n"
        f"| **Repository** | `{project.get('repo_name') or 'Workspace'}` |\n"
        f"| **Tech Stack** | {project.get('tech_stack') or 'See context'} |\n"
        f"| **AI Source** | {source_tool} |\n"
        f"| **Generated At** | {now_iso()} |\n\n"
        f"---\n\n"
    )

    body_content = pasted or stored_ctx

    if doc_type == "arch":
        section_intro = (
            "## 1. Project Overview\n\n"
            f"{project.get('description') or 'Architecture specification generated from stored project context.'}\n\n"
            "## 2. Architecture Specification & Synthesis\n\n"
            f"{body_content}\n\n"
        )
    elif doc_type == "tech":
        section_intro = (
            "## 1. Technical Overview\n\n"
            f"{project.get('description') or 'Developer technical documentation generated from stored project context.'}\n\n"
            "## 2. Implementation, APIs & Runbook Details\n\n"
            f"{body_content}\n\n"
        )
    else:
        section_intro = (
            f"## 1. Week {week_number} Status Summary\n\n"
            f"- **Current Phase:** `{project.get('phase', 'kickoff')}`\n"
            f"- **Tech Stack:** {project.get('tech_stack') or 'Not specified'}\n\n"
            "## 2. Deliverables, Technical Updates & Next Steps\n\n"
            f"{body_content}\n\n"
        )

    context_appendix = ""
    if stored_ctx and stored_ctx != body_content:
        excerpt = stored_ctx[-2500:]
        context_appendix = (
            "---\n\n"
            "## Appendix: Accumulated Project Context\n\n"
            f"{excerpt}\n"
        )

    return meta_block + section_intro + context_appendix, "structured-template"


def markdown_to_printable_html(doc: Dict[str, Any], md_text: str) -> str:
    """Render clean, printable standalone HTML for document downloads."""
    escaped = html.escape(md_text)
    title = html.escape(doc.get("title", "Project Document"))
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>{title}</title>
  <style>
    body {{
      font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
      max-width: 920px;
      margin: 36px auto;
      padding: 0 24px 48px;
      color: #1c2430;
      background: #ffffff;
      line-height: 1.6;
    }}
    .doc-banner {{
      border-bottom: 3px solid #ff9900;
      padding-bottom: 12px;
      margin-bottom: 24px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}
    .doc-brand {{
      font-weight: 700;
      color: #0d2953;
      font-size: 14px;
      letter-spacing: 0.04em;
      text-transform: uppercase;
    }}
    .doc-badge {{
      background: #fff5e6;
      border: 1px solid #ffd28a;
      color: #b45309;
      padding: 3px 10px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 600;
    }}
    pre.md-content {{
      white-space: pre-wrap;
      word-break: break-word;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 13.5px;
      background: #f8fafc;
      border: 1px solid #e1e4ea;
      border-radius: 6px;
      padding: 20px;
    }}
  </style>
</head>
<body>
  <div class="doc-banner">
    <span class="doc-brand">Algorizz Chassis Internal &bull; Project Doc Helper</span>
    <span class="doc-badge">{html.escape(doc.get("doc_type", "doc").upper())}</span>
  </div>
  <pre class="md-content">{escaped}</pre>
</body>
</html>
"""


def generate_and_store_document(
    project_id: str,
    doc_type: str,
    pasted_output: str = "",
    title: str = "",
    source_tool: str = "antigravity/claude",
    save_to_context: bool = True,
    use_llm: bool = True,
) -> Dict[str, Any]:
    """
    Store pasted AI output into project context (when provided & save_to_context=True),
    generate a structured document (arch | tech | weekly) using `.env` LLM,
    persist it to PostgreSQL + disk, and return metadata.
    """
    normalized_type = (doc_type or "arch").strip().lower()
    if normalized_type not in ("arch", "tech", "weekly", "runbook"):
        raise ValueError("doc_type must be one of: 'arch', 'tech', 'weekly', 'runbook'.")

    with _LOCK:
        ensure_dirs()
        state = load_doc_state()
        project = find_project(state, project_id)
        if not project:
            raise ValueError(f"Project '{project_id}' not found.")

        pasted = (pasted_output or "").strip()
        if not pasted and not (project.get("merged_context") or "").strip() and not (project.get("description") or "").strip():
            raise ValueError("Add a project description, stored context, or pasted AI output first.")

        if pasted and save_to_context:
            append_project_context(
                project_id=project["id"],
                pasted_output=pasted,
                source_tool=source_tool,
                doc_type=normalized_type,
            )
            state = load_doc_state()
            project = find_project(state, project["id"])
            assert project is not None

        metrics = compute_timeline_metrics(project, state.get("documents", []))
        week_num = metrics["week_number"]
        style_profile = get_project_style_profile(project)

        markdown, formatter_used = _synthesize_markdown_document(
            project=project,
            doc_type=normalized_type,
            pasted_output=pasted,
            title=title,
            week_number=week_num,
            source_tool=source_tool,
            use_llm=use_llm,
            style_profile=style_profile,
        )

        doc_id = new_id("doc")
        doc_title = title.strip() or (
            f"{project['name']} - Week {week_num} Report"
            if normalized_type == "weekly"
            else f"{project['name']} - {DOC_TYPE_LABELS[normalized_type]}"
        )
        proj_dir = DOCS_DIR / project["id"]
        proj_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{doc_id}_{sanitize_slug(doc_title)}.md"
        file_path = proj_dir / filename
        file_path.write_text(markdown, encoding="utf-8")

        doc_record = {
            "id": doc_id,
            "project_id": project["id"],
            "project_name": project["name"],
            "doc_type": normalized_type,
            "doc_label": DOC_TYPE_LABELS[normalized_type],
            "title": doc_title,
            "week_number": week_num,
            "phase": project.get("phase", "kickoff"),
            "source_tool": f"{source_tool} ({formatter_used})",
            "filename": filename,
            "file_path": str(file_path),
            "content": markdown,
            "created_at": now_iso(),
        }

        state["documents"].insert(0, doc_record)
        save_doc_state(state)
        return doc_record


def list_project_documents(project_id: Optional[str] = None) -> List[Dict[str, Any]]:
    state = load_doc_state()
    docs = state.get("documents", [])
    if project_id:
        docs = [d for d in docs if d.get("project_id") == project_id]
    return docs


def get_document_by_id(doc_id: str) -> Dict[str, Any]:
    state = load_doc_state()
    doc = find_document(state, doc_id)
    if not doc:
        raise FileNotFoundError(f"Document '{doc_id}' not found.")
    file_path = Path(doc.get("file_path", ""))
    if file_path.exists():
        doc = {**doc, "content": file_path.read_text(encoding="utf-8")}
    return doc


def delete_document(doc_id: str) -> bool:
    with _LOCK:
        state = load_doc_state()
        doc = find_document(state, doc_id)
        if not doc:
            return False
        file_path = Path(doc.get("file_path", ""))
        if file_path.exists():
            try:
                file_path.unlink()
            except OSError:
                pass
        state["documents"] = [d for d in state["documents"] if d.get("id") != doc_id]
        save_doc_state(state)
        return True


def upload_reference_docx(project_id: str, docx_bytes: bytes, filename: str = "reference.docx") -> Dict[str, Any]:
    """Analyze an uploaded reference `.docx`, extract style JSON, and save both for the project."""
    style_profile = analyze_reference_docx(docx_bytes, filename=filename)
    return save_project_reference_template(
        project_id=project_id,
        docx_bytes=docx_bytes,
        filename=filename,
        style_profile=style_profile,
    )


def export_document_docx(doc_id: str) -> tuple[Dict[str, Any], bytes]:
    """Export a stored document to `.docx` using the parent project's extracted `style_profile.json`."""
    state = load_doc_state()
    doc = get_document_by_id(doc_id)
    project = find_project(state, doc.get("project_id", ""))
    style_profile = get_project_style_profile(project) if project else {}
    docx_bytes = export_markdown_to_docx_bytes(doc, doc.get("content", ""), style_profile=style_profile)
    return doc, docx_bytes
