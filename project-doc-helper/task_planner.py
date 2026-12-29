"""
Timeline-Aware & Skill/Role-Matched Task Planner for project-doc-helper.
Generates structured project tasks from the uploaded Scope (PDF/DOCX), timeline dates,
and assigned Developer roster using the `.env` LLM with deterministic skill-matching fallback.
"""
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from doc_store import find_project, load_doc_state, new_id, now_iso, replace_project_tasks  # noqa: E402
from llm_client import call_env_llm  # noqa: E402


def _parse_date(val: str) -> datetime:
    try:
        return datetime.strptime((val or "")[:10], "%Y-%m-%d")
    except Exception:
        return datetime.now()


def _tokenize_skills(text: str) -> set[str]:
    return {t.strip().lower() for t in re.split(r"[,;/|\s]+", text or "") if len(t.strip()) >= 2}


def match_developer_by_skills(
    required_skills: str,
    required_role: str,
    developers: List[Dict[str, Any]],
    fallback_idx: int = 0,
) -> Dict[str, str]:
    """Select the developer whose skills and role best match the task requirements."""
    if not developers:
        return {"name": "", "role": required_role or ""}

    req_tokens = _tokenize_skills(required_skills) | _tokenize_skills(required_role)
    best_dev = developers[fallback_idx % len(developers)]
    best_score = -1

    for dev in developers:
        dev_tokens = _tokenize_skills(dev.get("skills", "")) | _tokenize_skills(dev.get("role", ""))
        overlap = len(req_tokens & dev_tokens)
        role_bonus = 2 if (required_role and required_role.lower() in (dev.get("role", "").lower())) else 0
        score = overlap * 2 + role_bonus
        if score > best_score:
            best_score = score
            best_dev = dev

    return {"name": best_dev.get("name", ""), "role": best_dev.get("role", "") or required_role}


def _compute_week_dates(start_dt: datetime, week_number: int) -> tuple[str, str]:
    wk_start = start_dt + timedelta(days=max(0, week_number - 1) * 7)
    wk_end = wk_start + timedelta(days=4)
    return wk_start.strftime("%Y-%m-%d"), wk_end.strftime("%Y-%m-%d")


def generate_tasks_for_project(project_id: str) -> Dict[str, Any]:
    """
    Generate a timeline-aligned task list from the project's Scope (PDF/DOCX),
    Context, Dates, and Developers roster using `.env` LLM + skill/role matching.
    """
    state = load_doc_state()
    project = find_project(state, project_id)
    if not project:
        raise ValueError(f"Project '{project_id}' not found.")

    developers: List[Dict[str, Any]] = project.get("developers", [])
    start_dt = _parse_date(project.get("start_date", ""))
    end_str = project.get("target_end_date", "")
    end_dt = _parse_date(end_str) if end_str else (start_dt + timedelta(days=27))
    total_days = max(7, (end_dt - start_dt).days)
    total_weeks = max(1, min(24, (total_days + 6) // 7))

    raw_scope = (project.get("scope_text") or "").strip()
    if len(raw_scope) > 6000:
        scope_excerpt = (
            raw_scope[:3500]
            + "\n\n[...middle section omitted for token budget...]\n\n"
            + raw_scope[-2500:]
        )
    else:
        scope_excerpt = raw_scope
    context_excerpt = (project.get("merged_context") or "").strip()[-3000:]
    dev_summary = [
        {"name": d.get("name"), "role": d.get("role"), "skills": d.get("skills")}
        for d in developers
    ]

    prompt = f"""You are an engineering project manager. Break down this project into concrete, timeline-scheduled tasks and assign each task to the best-matching developer based on their role and skills.

Project Name: {project.get('name')}
Description: {project.get('description') or 'N/A'}
Tech Stack: {project.get('tech_stack') or 'Auto-detect from scope'}
Timeline: {start_dt.strftime('%Y-%m-%d')} to {end_dt.strftime('%Y-%m-%d')} ({total_weeks} weeks total) | Current Phase: {project.get('phase', 'kickoff')}

Team / Developers Available:
{json.dumps(dev_summary, indent=2) if dev_summary else '[] (No developers added yet — specify ideal required_role and required_skills)'}

Project Scope Document ({project.get('scope_filename') or 'No file uploaded'}):
\"\"\"
{scope_excerpt or 'Use description and context below.'}
\"\"\"

Additional Stored Context:
\"\"\"
{context_excerpt or 'None'}
\"\"\"

Return strict JSON with key "tasks", an array of 6 to 12 tasks ordered chronologically across Weeks 1..{total_weeks}.
Each task object MUST have:
- "task_key": e.g. "TASK-01"
- "title": concise actionable task title
- "description": 1-2 sentence implementation detail grounded in the scope
- "phase": one of "kickoff", "build", "pre_release", "launch"
- "week_number": integer between 1 and {total_weeks}
- "required_role": e.g. "Backend Engineer", "Frontend Engineer", "DevOps Engineer", "QA Engineer"
- "required_skills": comma-separated skills e.g. "Python, PostgreSQL, Docker"
- "assigned_to": exact developer "name" from the Team list above whose role/skills match best (or "" if Team is empty)
- "priority": "HIGH", "MEDIUM", or "LOW"
- "estimated_hours": integer (e.g. 4, 8, 16)
"""

    llm_res = call_env_llm(
        prompt=prompt,
        system_prompt="You are a senior technical delivery lead. Always output valid JSON.",
        temperature=0.3,
        response_format="json",
        timeout=35,
    )

    generated: List[Dict[str, Any]] = []
    used_llm = False
    model_used = llm_res.get("model", "")

    if llm_res.get("ok") and llm_res.get("content"):
        try:
            parsed = json.loads(llm_res["content"])
            raw_tasks = parsed.get("tasks") or []
            dev_names = {d.get("name", "").lower(): d for d in developers}

            for idx, item in enumerate(raw_tasks, 1):
                wk = max(1, min(total_weeks, int(item.get("week_number") or 1)))
                s_date, d_date = _compute_week_dates(start_dt, wk)
                req_skills = str(item.get("required_skills") or project.get("tech_stack") or "")
                req_role = str(item.get("required_role") or "Developer")

                raw_assignee = str(item.get("assigned_to") or "").strip()
                matched_dev = dev_names.get(raw_assignee.lower())
                if matched_dev:
                    assigned_to = matched_dev.get("name", "")
                    assigned_role = matched_dev.get("role", "") or req_role
                else:
                    picked = match_developer_by_skills(req_skills, req_role, developers, fallback_idx=idx - 1)
                    assigned_to = picked["name"]
                    assigned_role = picked["role"]

                phase_val = str(item.get("phase") or "build").lower().strip()
                if phase_val not in ("kickoff", "build", "pre_release", "launch"):
                    phase_val = "build"

                prio_val = str(item.get("priority") or "MEDIUM").upper().strip()
                if prio_val not in ("HIGH", "MEDIUM", "LOW"):
                    prio_val = "MEDIUM"

                generated.append({
                    "id": new_id("task"),
                    "task_key": str(item.get("task_key") or f"TASK-{idx:02d}"),
                    "title": str(item.get("title") or f"Task {idx}"),
                    "description": str(item.get("description") or ""),
                    "phase": phase_val,
                    "week_number": wk,
                    "start_date": s_date,
                    "due_date": d_date,
                    "assigned_to": assigned_to,
                    "assigned_role": assigned_role,
                    "required_skills": req_skills,
                    "priority": prio_val,
                    "status": "TODO",
                    "estimated_hours": max(1, int(item.get("estimated_hours") or 8)),
                    "updated_at": now_iso(),
                })
            if generated:
                used_llm = True
        except Exception:
            generated = []

    if not generated:
        # Deterministic fallback based on timeline & skills
        blueprint = [
            ("Architecture & Scope Alignment", "kickoff", 1, "Architect / Tech Lead", "Architecture, System Design", "HIGH", 8),
            ("Database Schema & Core Models", "build", 1, "Backend Engineer", "PostgreSQL, Python, SQL", "HIGH", 12),
            ("API Endpoints & Business Logic", "build", min(2, total_weeks), "Backend Engineer", "Python, API, Backend", "HIGH", 16),
            ("Frontend Portal & UI Integration", "build", min(2, total_weeks), "Frontend Engineer", "HTML, CSS, JavaScript, React", "MEDIUM", 16),
            ("CI/CD Pipeline & Dev Deployment", "pre_release", min(3, total_weeks), "DevOps Engineer", "Docker, GitHub Actions, SSH, Nginx", "HIGH", 8),
            ("QA Verification & Documentation", "launch", total_weeks, "QA Engineer", "Testing, Documentation", "MEDIUM", 8),
        ]
        for idx, (title, ph, wk, role, skills, prio, hrs) in enumerate(blueprint, 1):
            s_date, d_date = _compute_week_dates(start_dt, wk)
            picked = match_developer_by_skills(skills, role, developers, fallback_idx=idx - 1)
            generated.append({
                "id": new_id("task"),
                "task_key": f"TASK-{idx:02d}",
                "title": title,
                "description": f"{title} for {project.get('name')} based on project scope.",
                "phase": ph,
                "week_number": wk,
                "start_date": s_date,
                "due_date": d_date,
                "assigned_to": picked["name"],
                "assigned_role": picked["role"],
                "required_skills": skills,
                "priority": prio,
                "status": "TODO",
                "estimated_hours": hrs,
                "updated_at": now_iso(),
            })

    replace_project_tasks(project["id"], generated)
    return {
        "used_llm": used_llm,
        "model": model_used if used_llm else "timeline-skill-fallback",
        "llm_error": "" if used_llm else llm_res.get("error", ""),
        "tasks": generated,
    }
